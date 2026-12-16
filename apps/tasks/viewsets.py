from typing import Any

from django.db import transaction
from django.db.models import Count, QuerySet, Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy

from rest_framework.decorators import action
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_204_NO_CONTENT,
)
from rest_framework.viewsets import ViewSet

from apps.abstracts.decorators import (
    find_queryset_object_by_query_pk,
    throttle,
    validate_serializer_data,
)
from apps.abstracts.mixins import DRFResponseMixin
from apps.abstracts.paginators import CustomCursorPagination, CustomPageNumberPagination
from apps.common.ratelimit import SCOPE_USER
from apps.tasks.access import projects_for_user
from apps.tasks.caches import TaskStatsCacheAccessor
from apps.tasks.models import Label, Task, TaskStatus, TimeEntry
from apps.tasks.permissions import (
    CanManageTask,
    IsProjectOwnerOrReadOnly,
    IsTimeEntryAuthor,
)
from apps.tasks.serializers import (
    LabelCreateSerializer,
    LabelListSerializer,
    LabelQuerySerializer,
    LabelUpdateSerializer,
    TaskCreateSerializer,
    TaskDetailSerializer,
    TaskListSerializer,
    TaskQuerySerializer,
    TaskStatusSerializer,
    TaskUpdateSerializer,
    TimeEntryCreateSerializer,
    TimeEntryDetailSerializer,
    TimeEntryListSerializer,
    TimeEntryQuerySerializer,
    TimeEntryUpdateSerializer,
)
from apps.tasks.services import EVENT_TASK_STATUS_CHANGED, publish_task_event

# Names for the "not found" messages of the decorator, so they are translated too.
TASK_ENTITY = gettext_lazy("Task")
LABEL_ENTITY = gettext_lazy("Label")
TIME_ENTRY_ENTITY = gettext_lazy("Time entry")


class TaskViewSet(DRFResponseMixin, ViewSet):
    """
    Task ViewSet for handling task-related actions.
    """

    queryset = Task.objects.select_related("project", "assignee", "created_by").prefetch_related("labels")
    permission_classes = (CanManageTask,)

    def get_user_tasks(self, request: DRFRequest) -> QuerySet[Task]:
        """Tasks of the user's projects. A task of another project gives 404, not 403."""
        return self.queryset.filter(project__in=projects_for_user(request.user))

    @validate_serializer_data(serializer_class=TaskQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns a list of tasks of the user's projects, one page at a time.
        Filters: ?project=1&status=done&priority=high
        """
        tasks = (
            self.get_user_tasks(request)
            .filter(**kwargs["validated_data"])
            .annotate(comments_count=Count("comments"))
        )
        return self.get_drf_response(
            request=request,
            data=tasks.order_by("-id"),
            serializer_class=TaskListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @validate_serializer_data(serializer_class=TaskCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Creates a new Task instance endpoint.
        """
        serializer: TaskCreateSerializer = kwargs["serializer"]
        task: Task = serializer.save()
        return self.get_drf_response(
            request=request,
            data=task,
            serializer_class=TaskDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Retrieves a specific Task instance by ID.
        """
        task: Task = kwargs["object"]
        self.check_object_permissions(request, task)
        return self.get_drf_response(
            request=request,
            data=task,
            serializer_class=TaskDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    @validate_serializer_data(serializer_class=TaskUpdateSerializer)
    def update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Updates a specific Task instance by ID.
        """
        found_task: Task = kwargs["object"]
        self.check_object_permissions(request, found_task)
        serializer: TaskUpdateSerializer = kwargs["serializer"]
        task: Task = serializer.save()
        return self.get_drf_response(
            request=request,
            data=task,
            serializer_class=TaskDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    @validate_serializer_data(serializer_class=TaskUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Partially updates a specific Task instance by ID.
        """
        found_task: Task = kwargs["object"]
        self.check_object_permissions(request, found_task)
        serializer: TaskUpdateSerializer = kwargs["serializer"]
        task: Task = serializer.save()
        return self.get_drf_response(
            request=request,
            data=task,
            serializer_class=TaskDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Deletes a specific Task instance by ID.
        """
        task: Task = kwargs["object"]
        self.check_object_permissions(request, task)
        task.delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(
        methods=("GET",),
        detail=False,
        url_path="my",
        url_name="my",
    )
    def get_my_tasks(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns the tasks assigned to the current user.
        """
        tasks = self.queryset.filter(assignee=request.user).annotate(comments_count=Count("comments"))
        return self.get_drf_response(
            request=request,
            data=tasks.order_by("-id"),
            serializer_class=TaskListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @action(
        methods=("GET",),
        detail=False,
        url_path="stats",
        url_name="stats",
    )
    @throttle(rate="30/m", key=SCOPE_USER)
    def get_stats(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns the number of tasks by status and the number of overdue ones.
        The answer is kept in Redis for 5 minutes.
        """
        data = TaskStatsCacheAccessor.get(user_id=request.user.id)
        if data is None:
            tasks = Task.objects.filter(project__in=projects_for_user(request.user))
            counts: dict[str, int] = {status: 0 for status in TaskStatus.values}
            for row in tasks.values("status").annotate(total=Count("id")):
                counts[row["status"]] = row["total"]
            data = {
                "by_status": counts,
                "overdue": tasks.filter(due_date__lt=timezone.localdate())
                .exclude(status=TaskStatus.DONE)
                .count(),
            }
            TaskStatsCacheAccessor.set(user_id=request.user.id, data=data)
        return DRFResponse(data=data, status=HTTP_200_OK)

    @action(
        methods=("PATCH",),
        detail=True,
        url_path="status",
        url_name="status",
    )
    @throttle(rate="10/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    @validate_serializer_data(serializer_class=TaskStatusSerializer)
    def change_status(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Changes only the status of a task.
        """
        task: Task = kwargs["object"]
        self.check_object_permissions(request, task)
        task.status = kwargs["validated_data"]["status"]
        task.save()
        transaction.on_commit(lambda: publish_task_event(EVENT_TASK_STATUS_CHANGED, task))
        return self.get_drf_response(
            request=request,
            data=task,
            serializer_class=TaskDetailSerializer,
        )

    @action(
        methods=("GET",),
        detail=True,
        url_path="time-spent",
        url_name="time-spent",
    )
    @find_queryset_object_by_query_pk(queryset=get_user_tasks, entity_name=TASK_ENTITY)
    def get_time_spent(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns the time logged on a task: the total and by user.
        """
        task: Task = kwargs["object"]
        self.check_object_permissions(request, task)
        entries = task.time_entries.all()
        by_user = entries.values("user").annotate(minutes=Sum("minutes")).order_by("user")
        return DRFResponse(
            data={
                "task": task.id,
                "total_minutes": entries.aggregate(total=Sum("minutes"))["total"] or 0,
                "by_user": list(by_user),
            },
            status=HTTP_200_OK,
        )


class LabelViewSet(DRFResponseMixin, ViewSet):
    """
    Label ViewSet for handling label-related actions.
    """

    queryset = Label.objects.select_related("project")
    permission_classes = (IsProjectOwnerOrReadOnly,)

    def get_user_labels(self, request: DRFRequest) -> QuerySet[Label]:
        """Labels of the user's projects. A label of another project gives 404, not 403."""
        return self.queryset.filter(project__in=projects_for_user(request.user))

    @validate_serializer_data(serializer_class=LabelQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns a list of labels of the user's projects. Filter: ?project=1
        """
        labels = self.get_user_labels(request).filter(**kwargs["validated_data"])
        return self.get_drf_response(
            request=request,
            data=labels.order_by("id"),
            serializer_class=LabelListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @validate_serializer_data(serializer_class=LabelCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Creates a new Label instance endpoint.
        """
        serializer: LabelCreateSerializer = kwargs["serializer"]
        label: Label = serializer.save()
        return self.get_drf_response(
            request=request,
            data=label,
            serializer_class=LabelListSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_labels, entity_name=LABEL_ENTITY)
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Retrieves a specific Label instance by ID.
        """
        label: Label = kwargs["object"]
        self.check_object_permissions(request, label)
        return self.get_drf_response(
            request=request,
            data=label,
            serializer_class=LabelListSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_labels, entity_name=LABEL_ENTITY)
    @validate_serializer_data(serializer_class=LabelUpdateSerializer)
    def update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Updates a specific Label instance by ID.
        """
        self.check_object_permissions(request, kwargs["object"])
        serializer: LabelUpdateSerializer = kwargs["serializer"]
        label: Label = serializer.save()
        return self.get_drf_response(
            request=request,
            data=label,
            serializer_class=LabelListSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_labels, entity_name=LABEL_ENTITY)
    @validate_serializer_data(serializer_class=LabelUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Partially updates a specific Label instance by ID.
        """
        self.check_object_permissions(request, kwargs["object"])
        serializer: LabelUpdateSerializer = kwargs["serializer"]
        label: Label = serializer.save()
        return self.get_drf_response(
            request=request,
            data=label,
            serializer_class=LabelListSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_labels, entity_name=LABEL_ENTITY)
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Deletes a specific Label instance by ID.
        """
        label: Label = kwargs["object"]
        self.check_object_permissions(request, label)
        label.delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)


class TimeEntryViewSet(DRFResponseMixin, ViewSet):
    """
    TimeEntry ViewSet for handling time-entry-related actions.
    """

    queryset = TimeEntry.objects.select_related("task__project")
    permission_classes = (IsTimeEntryAuthor,)

    def get_user_entries(self, request: DRFRequest) -> QuerySet[TimeEntry]:
        """Time entries of the user's projects. Another project's entry gives 404, not 403."""
        return self.queryset.filter(task__project__in=projects_for_user(request.user))

    @validate_serializer_data(serializer_class=TimeEntryQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Returns time entries of the user's projects (a feed). Filter: ?task=1
        """
        entries = self.get_user_entries(request).filter(**kwargs["validated_data"])
        return self.get_drf_response(
            request=request,
            data=entries,
            serializer_class=TimeEntryListSerializer,
            many=True,
            paginator=CustomCursorPagination(),
        )

    @validate_serializer_data(serializer_class=TimeEntryCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Creates a new TimeEntry instance endpoint.
        """
        serializer: TimeEntryCreateSerializer = kwargs["serializer"]
        entry: TimeEntry = serializer.save()
        return self.get_drf_response(
            request=request,
            data=entry,
            serializer_class=TimeEntryDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_entries, entity_name=TIME_ENTRY_ENTITY)
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Retrieves a specific TimeEntry instance by ID.
        """
        entry: TimeEntry = kwargs["object"]
        self.check_object_permissions(request, entry)
        return self.get_drf_response(
            request=request,
            data=entry,
            serializer_class=TimeEntryDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_entries, entity_name=TIME_ENTRY_ENTITY)
    @validate_serializer_data(serializer_class=TimeEntryUpdateSerializer)
    def update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Updates a specific TimeEntry instance by ID.
        """
        self.check_object_permissions(request, kwargs["object"])
        serializer: TimeEntryUpdateSerializer = kwargs["serializer"]
        entry: TimeEntry = serializer.save()
        return self.get_drf_response(
            request=request,
            data=entry,
            serializer_class=TimeEntryDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_entries, entity_name=TIME_ENTRY_ENTITY)
    @validate_serializer_data(serializer_class=TimeEntryUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Partially updates a specific TimeEntry instance by ID.
        """
        self.check_object_permissions(request, kwargs["object"])
        serializer: TimeEntryUpdateSerializer = kwargs["serializer"]
        entry: TimeEntry = serializer.save()
        return self.get_drf_response(
            request=request,
            data=entry,
            serializer_class=TimeEntryDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=get_user_entries, entity_name=TIME_ENTRY_ENTITY)
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        Deletes a specific TimeEntry instance by ID.
        """
        entry: TimeEntry = kwargs["object"]
        self.check_object_permissions(request, entry)
        entry.delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

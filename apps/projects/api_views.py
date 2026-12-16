from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_202_ACCEPTED,
    HTTP_204_NO_CONTENT,
    HTTP_400_BAD_REQUEST,
)
from rest_framework.viewsets import ViewSet

from apps.abstracts.decorators import (
    find_queryset_object_by_query_pk,
    throttle,
    validate_serializer_data,
)
from apps.abstracts.mixins import DRFResponseMixin
from apps.abstracts.paginators import CustomPageNumberPagination
from apps.common.ratelimit import SCOPE_USER
from apps.tasks.models import TaskStatus

from .models import Milestone, Project, ProjectLink
from .permissions import (
    IsProjectItemOwnerOrReadOnly,
    IsProjectOwnerOrMemberReadOnly,
    is_project_owner,
)
from .serializers import (
    MilestoneCreateSerializer,
    MilestoneListSerializer,
    MilestoneQuerySerializer,
    MilestoneUpdateSerializer,
    ProjectCreateSerializer,
    ProjectDetailSerializer,
    ProjectLinkCreateSerializer,
    ProjectLinkListSerializer,
    ProjectLinkQuerySerializer,
    ProjectLinkUpdateSerializer,
    ProjectListSerializer,
    ProjectQuerySerializer,
    ProjectStatusSerializer,
    ProjectUpdateSerializer,
    TransferOwnershipSerializer,
)
from .services import (
    EVENT_PROJECT_CREATED,
    EVENT_PROJECT_STATUS_CHANGED,
    get_project_members,
    get_project_stats,
    projects_with_counts,
    publish_project_event,
    visible_projects,
)
from .tasks import email_project_report, notify_status_changed


def user_projects(view: Any, request: DRFRequest) -> QuerySet[Project]:
    """Projects of the user with the numbers. Others' projects give 404, not 403."""
    return projects_with_counts(visible_projects(request.user))


def user_milestones(view: Any, request: DRFRequest) -> QuerySet[Milestone]:
    return Milestone.objects.select_related("project").filter(
        project__in=visible_projects(request.user)
    )


def user_links(view: Any, request: DRFRequest) -> QuerySet[ProjectLink]:
    return ProjectLink.objects.select_related("project").filter(
        project__in=visible_projects(request.user)
    )


def check_project_owner(request: DRFRequest, project: Project) -> None:
    """New milestones and links: only the project owner can add them."""
    if not is_project_owner(request.user, project):
        raise PermissionDenied(_("Only the project owner can do this."))


class ProjectViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /projects?status=Active&search=flow&ordering=-deadline
    POST   /projects                              create (the owner is me)
    GET    /projects/{id}                         one project with milestones and links
    PATCH  /projects/{id}                         update (owner)
    DELETE /projects/{id}                         delete (owner, only without tasks)
    GET    /projects/{id}/stats                   numbers, cached in Redis for 5 minutes
    GET    /projects/{id}/report                  stats + overdue tasks + open milestones
    GET    /projects/{id}/members                 owner and team members
    POST   /projects/{id}/change-status           {"status": "Active"}
    POST   /projects/{id}/transfer-ownership      {"user": 5}
    POST   /projects/{id}/email-report            CSV report by email (Celery)
    """

    permission_classes = (IsProjectOwnerOrMemberReadOnly,)

    @validate_serializer_data(serializer_class=ProjectQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        projects = user_projects(self, request)
        if filters.get("status"):
            projects = projects.filter(status=filters["status"])
        if filters.get("search"):
            projects = projects.filter(
                Q(name__icontains=filters["search"]) | Q(description__icontains=filters["search"])
            )
        projects = projects.order_by(filters.get("ordering", "-created_at"), "-id")
        return self.get_drf_response(
            request=request,
            data=projects,
            serializer_class=ProjectListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="10/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=ProjectCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["serializer"].save(owner=request.user)
        transaction.on_commit(lambda: publish_project_event(EVENT_PROJECT_CREATED, project))
        return self.get_drf_response(
            request=request,
            data=user_projects(self, request).get(pk=project.pk),
            serializer_class=ProjectDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["object"]
        self.check_object_permissions(request, project)
        return self.get_drf_response(
            request=request, data=project, serializer_class=ProjectDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    @validate_serializer_data(serializer_class=ProjectUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        project: Project = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request, data=project, serializer_class=ProjectDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["object"]
        self.check_object_permissions(request, project)
        try:
            project.delete()
        except ProtectedError:
            return DRFResponse(
                data={"detail": _("Delete the tasks of this project first.")},
                status=HTTP_400_BAD_REQUEST,
            )
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("GET",), detail=True, url_path="stats", url_name="stats")
    @throttle(rate="30/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def stats(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return DRFResponse(data=get_project_stats(kwargs["object"]), status=HTTP_200_OK)

    @action(methods=("GET",), detail=True, url_path="report", url_name="report")
    @throttle(rate="10/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def report(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["object"]
        self.check_object_permissions(request, project)
        today = timezone.localdate()
        overdue = project.tasks.filter(due_date__lt=today).exclude(status=TaskStatus.DONE)
        open_milestones = project.milestones.filter(is_completed=False)
        return DRFResponse(
            data={
                "project": ProjectDetailSerializer(project, context={"request": request}).data,
                "stats": get_project_stats(project),
                "overdue_tasks": list(overdue.values("id", "title", "due_date")),
                "open_milestones": list(open_milestones.values("id", "title", "due_date")),
            },
            status=HTTP_200_OK,
        )

    @action(methods=("GET",), detail=True, url_path="members", url_name="members")
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def members(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return DRFResponse(data=get_project_members(kwargs["object"]), status=HTTP_200_OK)

    @action(methods=("POST",), detail=True, url_path="change-status", url_name="change-status")
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    @validate_serializer_data(serializer_class=ProjectStatusSerializer)
    def change_status(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        project: Project = kwargs["serializer"].save()
        transaction.on_commit(lambda: notify_status_changed.delay(project.pk))
        transaction.on_commit(
            lambda: publish_project_event(EVENT_PROJECT_STATUS_CHANGED, project)
        )
        return self.get_drf_response(
            request=request, data=project, serializer_class=ProjectDetailSerializer
        )

    @action(
        methods=("POST",), detail=True,
        url_path="transfer-ownership", url_name="transfer-ownership",
    )
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    @validate_serializer_data(serializer_class=TransferOwnershipSerializer)
    def transfer_ownership(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["object"]
        self.check_object_permissions(request, project)
        project.owner = kwargs["validated_data"]["user"]
        project.save()
        return self.get_drf_response(
            request=request, data=project, serializer_class=ProjectDetailSerializer
        )

    @action(methods=("POST",), detail=True, url_path="email-report", url_name="email-report")
    @throttle(rate="5/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=user_projects, entity_name="Project")
    def email_report(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        project: Project = kwargs["object"]
        self.check_object_permissions(request, project)
        email: str = request.user.email
        language: str = request.user.preferred_language
        transaction.on_commit(lambda: email_project_report.delay(project.pk, email, language))
        return DRFResponse(
            data={"detail": _("The report will be sent to your email.")},
            status=HTTP_202_ACCEPTED,
        )


class MilestoneViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /milestones?project=1&is_completed=false
    POST   /milestones           create (project owner)
    GET    /milestones/{id}
    PATCH  /milestones/{id}      update (project owner)
    DELETE /milestones/{id}      delete (project owner)
    """

    permission_classes = (IsProjectItemOwnerOrReadOnly,)

    @validate_serializer_data(serializer_class=MilestoneQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        milestones = user_milestones(self, request)
        if filters.get("project"):
            milestones = milestones.filter(project_id=filters["project"])
        if filters.get("is_completed") is not None:
            milestones = milestones.filter(is_completed=filters["is_completed"])
        return self.get_drf_response(
            request=request,
            data=milestones,
            serializer_class=MilestoneListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @validate_serializer_data(serializer_class=MilestoneCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        check_project_owner(request, kwargs["validated_data"]["project"])
        milestone: Milestone = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request,
            data=milestone,
            serializer_class=MilestoneListSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_milestones, entity_name="Milestone")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=MilestoneListSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_milestones, entity_name="Milestone")
    @validate_serializer_data(serializer_class=MilestoneUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        milestone: Milestone = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request, data=milestone, serializer_class=MilestoneListSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_milestones, entity_name="Milestone")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)


class ProjectLinkViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /project-links?project=1
    POST   /project-links           create (project owner, one URL once per project)
    GET    /project-links/{id}
    PATCH  /project-links/{id}      update (project owner)
    DELETE /project-links/{id}      delete (project owner)
    """

    permission_classes = (IsProjectItemOwnerOrReadOnly,)

    @validate_serializer_data(serializer_class=ProjectLinkQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        links = user_links(self, request)
        if kwargs["validated_data"].get("project"):
            links = links.filter(project_id=kwargs["validated_data"]["project"])
        return self.get_drf_response(
            request=request,
            data=links,
            serializer_class=ProjectLinkListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @validate_serializer_data(serializer_class=ProjectLinkCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        check_project_owner(request, kwargs["validated_data"]["project"])
        link: ProjectLink = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request,
            data=link,
            serializer_class=ProjectLinkListSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_links, entity_name="Project link")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=ProjectLinkListSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_links, entity_name="Project link")
    @validate_serializer_data(serializer_class=ProjectLinkUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        link: ProjectLink = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request, data=link, serializer_class=ProjectLinkListSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_links, entity_name="Project link")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

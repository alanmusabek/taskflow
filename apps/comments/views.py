from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.status import HTTP_200_OK, HTTP_201_CREATED, HTTP_204_NO_CONTENT
from rest_framework.viewsets import ViewSet

from apps.abstracts.decorators import (
    find_queryset_object_by_query_pk,
    throttle,
    validate_serializer_data,
)
from apps.abstracts.mixins import DRFResponseMixin
from apps.abstracts.paginators import CustomPageNumberPagination
from apps.common.ratelimit import SCOPE_USER
from apps.tasks.models import Task

from .access import can_access_task, comments_visible_to
from .models import Comment, Mention
from .permissions import IsAuthorOrProjectAdmin, IsTaskParticipant
from .serializers import (
    CommentCreateSerializer,
    CommentDetailSerializer,
    CommentListSerializer,
    CommentQuerySerializer,
    CommentUpdateSerializer,
    ReactSerializer,
    TaskQuerySerializer,
)
from .services import (
    EVENT_COMMENT_CREATED,
    get_reaction_summary,
    get_task_comment_count,
    publish_comment_event,
    sync_mentions,
    toggle_reaction,
)
from .tasks import notify_mentioned_users, notify_task_assignee


def user_comments(view: Any, request: DRFRequest) -> QuerySet[Comment]:
    """Comments the user may see. Others' comments give 404, not 403."""
    return comments_visible_to(request.user).select_related("task").prefetch_related("mentions")


class CommentViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /comments?task=1&author=2&search=bug   list (only your projects)
    POST   /comments                              create a comment
    GET    /comments/{id}                         retrieve
    PATCH  /comments/{id}                         edit (author or project admin)
    DELETE /comments/{id}                         delete (author or project admin)
    POST   /comments/{id}/react                   set / remove my reaction
    GET    /comments/{id}/reactions               reaction counters (cached)
    GET    /comments/count?task=1                 number of comments of a task (cached)
    GET    /comments/my-mentions                  comments where I am @mentioned
    """

    permission_classes = (IsTaskParticipant, IsAuthorOrProjectAdmin)

    @validate_serializer_data(serializer_class=CommentQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        comments = user_comments(self, request)
        if filters.get("task"):
            comments = comments.filter(task_id=filters["task"])
        if filters.get("author"):
            comments = comments.filter(author_id=filters["author"])
        if filters.get("search"):
            comments = comments.filter(content__icontains=filters["search"])
        return self.get_drf_response(
            request=request,
            data=comments.order_by("created_at", "id"),
            serializer_class=CommentListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="20/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=CommentCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        comment: Comment = kwargs["serializer"].save(author=request.user)
        self._after_save(comment, created=True)
        return self.get_drf_response(
            request=request,
            data=user_comments(self, request).get(pk=comment.pk),
            serializer_class=CommentDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=user_comments, entity_name="Comment")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=CommentDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=user_comments, entity_name="Comment")
    @validate_serializer_data(serializer_class=CommentUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        comment: Comment = kwargs["serializer"].save()
        self._after_save(comment, created=False)
        return self.get_drf_response(
            request=request,
            data=user_comments(self, request).get(pk=comment.pk),
            serializer_class=CommentDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=user_comments, entity_name="Comment")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    def _after_save(self, comment: Comment, created: bool) -> None:
        """Mentions now; emails, notifications and the live event after the commit."""
        new_user_ids = sync_mentions(comment)

        def send_notifications() -> None:
            if new_user_ids:
                notify_mentioned_users.delay(comment.pk, new_user_ids)
            if created:
                notify_task_assignee.delay(comment.pk)
                publish_comment_event(EVENT_COMMENT_CREATED, comment, new_user_ids)

        # Send only after the comment is really saved in the database.
        transaction.on_commit(send_notifications)

    # --- business endpoints ------------------------------------------------

    @action(methods=("POST",), detail=True, url_path="react", url_name="react")
    @throttle(rate="30/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=user_comments, entity_name="Comment")
    @validate_serializer_data(serializer_class=ReactSerializer)
    def react(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Body: {"kind": "like"}. A second call with the same kind removes it."""
        comment: Comment = kwargs["object"]
        self.check_object_permissions(request, comment)
        kind: str = kwargs["validated_data"]["kind"]
        active = toggle_reaction(comment, request.user, kind)
        return DRFResponse(
            data={"kind": kind, "active": active, "reactions": get_reaction_summary(comment.pk)},
            status=HTTP_200_OK,
        )

    @action(methods=("GET",), detail=True, url_path="reactions", url_name="reactions")
    @find_queryset_object_by_query_pk(queryset=user_comments, entity_name="Comment")
    def reactions(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return DRFResponse(data=get_reaction_summary(kwargs["object"].pk), status=HTTP_200_OK)

    @action(methods=("GET",), detail=False, url_path="count", url_name="count")
    @validate_serializer_data(serializer_class=TaskQuerySerializer)
    def count(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        task_id: int = kwargs["validated_data"]["task"]
        task = Task.objects.select_related("project").filter(pk=task_id).first()
        if task is None or not can_access_task(request.user, task):
            # Do not reveal whether the task exists.
            raise PermissionDenied()
        return DRFResponse(
            data={"task": task.pk, "count": get_task_comment_count(task.pk)},
            status=HTTP_200_OK,
        )

    @action(methods=("GET",), detail=False, url_path="my-mentions", url_name="my-mentions")
    def my_mentions(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        mentioned_ids = Mention.objects.filter(user=request.user).values("comment_id")
        comments = user_comments(self, request).filter(pk__in=mentioned_ids)
        return self.get_drf_response(
            request=request,
            data=comments.order_by("-created_at", "-id"),
            serializer_class=CommentListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

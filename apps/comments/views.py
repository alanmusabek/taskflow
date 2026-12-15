from django.db import transaction
from django.utils.translation import gettext as _
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.common.ratelimit import rate_limit
from apps.tasks.models import Task

from .access import can_access_task, comments_visible_to
from .models import Comment, Mention
from .permissions import IsAuthorOrProjectAdmin, IsTaskParticipant
from .serializers import CommentSerializer, ReactSerializer
from .services import (
    get_reaction_summary,
    get_task_comment_count,
    sync_mentions,
    toggle_reaction,
)
from .tasks import notify_mentioned_users, notify_task_assignee


class CommentViewSet(viewsets.ModelViewSet):
    """
    POST   /api/comments/                  create a comment
    GET    /api/comments/?task=1           list (only your projects)
    GET    /api/comments/{id}/             retrieve
    PATCH  /api/comments/{id}/             edit (author or project admin)
    DELETE /api/comments/{id}/             delete (author or project admin)
    POST   /api/comments/{id}/react/       set / remove my reaction
    GET    /api/comments/{id}/reactions/   reaction counters (cached)
    GET    /api/comments/count/?task=1     number of comments of a task (cached)
    GET    /api/comments/my-mentions/      comments where I am @mentioned
    """

    serializer_class = CommentSerializer
    permission_classes = [IsTaskParticipant, IsAuthorOrProjectAdmin]
    http_method_names = ["get", "post", "patch", "delete"]
    filterset_fields = ("task", "author")
    search_fields = ("content",)

    def get_queryset(self):
        return comments_visible_to(self.request.user).prefetch_related("mentions")

    @rate_limit(scope="user", rate="20/m")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        comment = serializer.save(author=self.request.user)
        self._after_save(comment, notify_assignee=True)

    def perform_update(self, serializer):
        comment = serializer.save()
        self._after_save(comment, notify_assignee=False)

    def _after_save(self, comment: Comment, notify_assignee: bool) -> None:
        new_user_ids = sync_mentions(comment)

        def send_notifications():
            if new_user_ids:
                notify_mentioned_users.delay(comment.pk, new_user_ids)
            if notify_assignee:
                notify_task_assignee.delay(comment.pk)

        # Send only after the comment is really saved in the database.
        transaction.on_commit(send_notifications)

    # --- business endpoints ------------------------------------------------

    @action(detail=True, methods=["post"])
    @rate_limit(scope="user", rate="30/m")
    def react(self, request, pk=None):
        """Body: {"kind": "like"}. A second call with the same kind removes it."""
        comment = self.get_object()

        serializer = ReactSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kind = serializer.validated_data["kind"]

        active = toggle_reaction(comment, request.user, kind)
        return Response(
            {
                "kind": kind,
                "active": active,
                "reactions": get_reaction_summary(comment.pk),
            }
        )

    @action(detail=True, methods=["get"])
    def reactions(self, request, pk=None):
        comment = self.get_object()
        return Response(get_reaction_summary(comment.pk))

    @action(detail=False, methods=["get"])
    def count(self, request):
        task = self._get_task_from_query(request)
        return Response(
            {"task": task.pk, "count": get_task_comment_count(task.pk)}
        )

    @action(detail=False, methods=["get"], url_path="my-mentions")
    def my_mentions(self, request):
        mentioned_ids = Mention.objects.filter(user=request.user).values(
            "comment_id"
        )
        queryset = self.filter_queryset(
            self.get_queryset().filter(pk__in=mentioned_ids).order_by("-created_at")
        )
        page = self.paginate_queryset(queryset)
        serializer = self.get_serializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    @staticmethod
    def _get_task_from_query(request) -> Task:
        try:
            task_id = int(request.query_params.get("task", ""))
        except ValueError:
            raise ValidationError({"task": _("Query parameter 'task' is required.")})

        task = Task.objects.select_related("project").filter(pk=task_id).first()
        if task is None or not can_access_task(request.user, task):
            # Do not reveal whether the task exists.
            raise PermissionDenied()
        return task

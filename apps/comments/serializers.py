from typing import Any

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.accounts.serializers import UserShortSerializer
from apps.tasks.models import Task

from .access import can_access_task
from .models import Comment, Reaction


class TaskShortSerializer(serializers.ModelSerializer):
    """The task inside a comment."""

    class Meta:
        model = Task
        fields = ("id", "title", "project")
        read_only_fields = fields


class CommentListSerializer(serializers.ModelSerializer):
    """GET /comments: the author is an object, mentions are user ids."""

    author = UserShortSerializer(read_only=True)
    mentions = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = ("id", "task", "author", "content", "mentions", "created_at", "updated_at")
        read_only_fields = fields

    def get_mentions(self, obj: Comment) -> list[int]:
        # prefetch_related("mentions") in the view: no query per comment.
        return [mention.user_id for mention in obj.mentions.all()]


class CommentDetailSerializer(CommentListSerializer):
    """GET /comments/<id>: also the task as an object."""

    task = TaskShortSerializer(read_only=True)

    class Meta(CommentListSerializer.Meta):
        pass


class CommentQuerySerializer(serializers.Serializer):
    """Filters of GET /comments: ?task=1&author=2&search=bug."""

    task = serializers.IntegerField(required=False, min_value=1)
    author = serializers.IntegerField(required=False, min_value=1)
    search = serializers.CharField(required=False, max_length=100)


class ContentMixin:
    """Comment.save() runs full_clean(); an empty text here is a 400, not a 500."""

    def validate_content(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError(_("Comment cannot be empty."))
        return value


class CommentCreateSerializer(ContentMixin, serializers.ModelSerializer):
    """POST /comments: {"task": 1, "content": "Hi @user@example.com"}."""

    class Meta:
        model = Comment
        fields = ("task", "content")

    def validate_task(self, task: Task) -> Task:
        if not can_access_task(self.context["request"].user, task):
            raise serializers.ValidationError(_("You have no access to this task."))
        return task


class CommentUpdateSerializer(ContentMixin, serializers.ModelSerializer):
    """PATCH /comments/<id>: only the text can be changed."""

    class Meta:
        model = Comment
        fields = ("content",)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "task" in self.initial_data:
            raise serializers.ValidationError({"task": _("Task cannot be changed.")})
        return attrs


class ReactSerializer(serializers.Serializer):
    """POST /comments/<id>/react: {"kind": "like"}."""

    kind = serializers.ChoiceField(choices=Reaction.Kind.choices)


class TaskQuerySerializer(serializers.Serializer):
    """GET /comments/count?task=1."""

    task = serializers.IntegerField(
        min_value=1,
        error_messages={"required": _("Query parameter 'task' is required.")},
    )

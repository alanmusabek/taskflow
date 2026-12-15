from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .access import can_access_task
from .models import Comment, Reaction


class CommentSerializer(serializers.ModelSerializer):
    author_email = serializers.EmailField(source="author.email", read_only=True)
    mentions = serializers.SerializerMethodField()

    class Meta:
        model = Comment
        fields = (
            "id",
            "task",
            "author",
            "author_email",
            "content",
            "mentions",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("author", "created_at", "updated_at")

    def get_mentions(self, obj) -> list[int]:
        return [mention.user_id for mention in obj.mentions.all()]

    def validate_task(self, task):
        if self.instance is not None and task != self.instance.task:
            raise serializers.ValidationError(_("Task cannot be changed."))

        user = self.context["request"].user
        if not can_access_task(user, task):
            raise serializers.ValidationError(
                _("You have no access to this task.")
            )
        return task

    def validate_content(self, value: str) -> str:
        # Comment.save() runs full_clean(); catching an empty text here
        # turns it into a 400 instead of a server error.
        value = value.strip()
        if not value:
            raise serializers.ValidationError(_("Comment cannot be empty."))
        return value


class ReactSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Reaction.Kind.choices)

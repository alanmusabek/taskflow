from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _


class Comment(models.Model):
    """A discussion message attached to a task."""

    task = models.ForeignKey(
        "tasks.Task",
        on_delete=models.CASCADE,
        related_name="comments",
        verbose_name=_("task"),
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="comments",
        verbose_name=_("author"),
    )
    content = models.TextField(_("content"))
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        ordering = ("created_at",)
        verbose_name = _("comment")
        verbose_name_plural = _("comments")
        indexes = [
            models.Index(fields=("task", "created_at"), name="comment_task_created_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(content=""), name="comment_content_not_empty"
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.content is not None:
            self.content = self.content.strip()
        if not self.content:
            raise ValidationError({"content": _("Comment cannot be empty.")})

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"Comment #{self.pk} by {self.author_id} on task {self.task_id}"


class Mention(models.Model):
    """A user who was @mentioned in a comment."""

    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="mentions",
        verbose_name=_("comment"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="mentions",
        verbose_name=_("user"),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("mention")
        verbose_name_plural = _("mentions")
        constraints = [
            models.UniqueConstraint(
                fields=("comment", "user"), name="unique_mention_per_comment"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} mentioned in comment {self.comment_id}"


class Reaction(models.Model):
    """An emoji-like reaction of a user to a comment."""

    KIND_MAX_LENGTH = 10

    class Kind(models.TextChoices):
        LIKE = "like", _("Like")
        LOVE = "love", _("Love")
        LAUGH = "laugh", _("Laugh")
        SAD = "sad", _("Sad")

    comment = models.ForeignKey(
        Comment,
        on_delete=models.CASCADE,
        related_name="reactions",
        verbose_name=_("comment"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reactions",
        verbose_name=_("user"),
    )
    kind = models.CharField(_("kind"), max_length=KIND_MAX_LENGTH, choices=Kind.choices)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("reaction")
        verbose_name_plural = _("reactions")
        constraints = [
            models.UniqueConstraint(
                fields=("comment", "user", "kind"),
                name="unique_reaction_per_user_and_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} by {self.user_id} on comment {self.comment_id}"

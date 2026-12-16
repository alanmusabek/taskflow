"""Celery tasks of comments. Arguments are ids: the JSON serializer is used."""

from datetime import timedelta

from celery import shared_task
from django.contrib.auth import get_user_model
from django.db.models import Count, F
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from apps.accounts.services import notify

from .models import Comment, Mention


@shared_task
def notify_mentioned_users(comment_id: int, user_ids: list[int]) -> int:
    """On demand: tell the users who were just @mentioned in a comment."""
    comment = (
        Comment.objects.filter(pk=comment_id)
        .select_related("task", "author")
        .first()
    )
    if comment is None:
        return 0

    mentions = Mention.objects.filter(
        comment=comment, user_id__in=user_ids
    ).exclude(user_id=comment.author_id).select_related("user")

    sent = 0
    for mention in mentions:
        # The text is written in the language of the person who receives it.
        with translation.override(mention.user.preferred_language):
            title = _("%(author)s mentioned you") % {"author": comment.author.email}
            message = _("Task «%(task)s»: %(text)s") % {
                "task": comment.task.title,
                "text": comment.content[:100],
            }
        notify(mention.user, title, message)
        sent += 1
    return sent


@shared_task
def notify_task_assignee(comment_id: int) -> bool:
    """On demand: tell the task assignee about a new comment."""
    comment = (
        Comment.objects.filter(pk=comment_id)
        .select_related("task__assignee", "author")
        .first()
    )
    if comment is None:
        return False

    assignee = comment.task.assignee
    if assignee is None or assignee.pk == comment.author_id:
        return False

    with translation.override(assignee.preferred_language):
        title = _("New comment on «%(task)s»") % {"task": comment.task.title}
        message = f"{comment.author.email}: {comment.content[:100]}"
    notify(assignee, title, message)
    return True


@shared_task
def send_daily_comment_digest() -> int:
    """Periodic (Celery Beat): one notification per assignee with the number
    of comments written on their tasks during the last 24 hours."""
    since = timezone.now() - timedelta(hours=24)
    rows = (
        Comment.objects.filter(created_at__gte=since, task__assignee__isnull=False)
        .exclude(author_id=F("task__assignee"))
        .values("task__assignee")
        .annotate(total=Count("id"))
    )

    users = get_user_model().objects.in_bulk(
        [row["task__assignee"] for row in rows]
    )
    sent = 0
    for row in rows:
        user = users.get(row["task__assignee"])
        if user is None:
            continue
        with translation.override(user.preferred_language):
            title = _("Daily comments digest")
            message = ngettext(
                "%(count)d new comment on your tasks in the last 24 hours.",
                "%(count)d new comments on your tasks in the last 24 hours.",
                row["total"],
            ) % {"count": row["total"]}
        notify(user, title, message)
        sent += 1
    return sent

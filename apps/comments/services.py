"""Business logic of comments: mentions, reactions and the Redis cache."""

import re
from typing import Any

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import transaction
from django.db.models import Count

from apps.common.pubsub import publish_event

from .models import Comment, Mention, Reaction

CACHE_TIMEOUT = 5 * 60  # 5 minutes

# Name of the Pub/Sub event of this app (python manage.py listenevents).
EVENT_COMMENT_CREATED = "comment.created"

# "@name@example.com": users log in with e-mail, so a mention is an e-mail.
MENTION_RE = re.compile(r"@([\w.+-]+@[\w-]+(?:\.[\w-]+)+)")


# --- mentions ---------------------------------------------------------------

def sync_mentions(comment: Comment) -> list[int]:
    """Make Mention rows match the comment text.

    Returns ids of the users who were mentioned for the first time
    (they are the ones who should get a notification).
    """
    emails = {email.lower() for email in MENTION_RE.findall(comment.content)}
    users = get_user_model().objects.filter(email__in=emails, is_active=True)
    user_ids = set(users.values_list("pk", flat=True))

    comment.mentions.exclude(user_id__in=user_ids).delete()

    existing = set(comment.mentions.values_list("user_id", flat=True))
    new_ids = sorted(user_ids - existing)
    Mention.objects.bulk_create(
        [Mention(comment=comment, user_id=user_id) for user_id in new_ids]
    )
    return new_ids


# --- cache: number of comments of a task -----------------------------------

def task_count_key(task_id: int) -> str:
    return f"comments:task:{task_id}:count"


def get_task_comment_count(task_id: int) -> int:
    count = cache.get(task_count_key(task_id))
    if count is None:
        count = Comment.objects.filter(task_id=task_id).count()
        cache.set(task_count_key(task_id), count, CACHE_TIMEOUT)
    return count


def invalidate_task_comment_count(task_id: int) -> None:
    cache.delete(task_count_key(task_id))


# --- cache: reactions of a comment -----------------------------------------

def reactions_key(comment_id: int) -> str:
    return f"comments:comment:{comment_id}:reactions"


def get_reaction_summary(comment_id: int) -> dict[str, int]:
    """{"like": 2, "love": 0, ...} for every kind of reaction."""
    summary = cache.get(reactions_key(comment_id))
    if summary is None:
        summary = {kind: 0 for kind in Reaction.Kind.values}
        rows = (
            Reaction.objects.filter(comment_id=comment_id)
            .values("kind")
            .annotate(total=Count("id"))
        )
        for row in rows:
            summary[row["kind"]] = row["total"]
        cache.set(reactions_key(comment_id), summary, CACHE_TIMEOUT)
    return summary


def invalidate_reaction_summary(comment_id: int) -> None:
    cache.delete(reactions_key(comment_id))


# --- reactions --------------------------------------------------------------

def toggle_reaction(comment: Comment, user: Any, kind: str) -> bool:
    """Add the reaction, or remove it if it already exists.

    Returns True when the reaction is now set, False when it was removed.
    """
    with transaction.atomic():
        reaction, created = Reaction.objects.get_or_create(
            comment=comment, user=user, kind=kind
        )
        if not created:
            reaction.delete()
    return created


# --- live events ------------------------------------------------------------

def publish_comment_event(event: str, comment: Comment, mentioned_ids: list[int]) -> None:
    """Send a live event about the comment to Redis Pub/Sub."""
    publish_event(
        event,
        {
            "comment_id": comment.pk,
            "task_id": comment.task_id,
            "author_id": comment.author_id,
            "mentioned_user_ids": mentioned_ids,
        },
    )

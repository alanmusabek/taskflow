from typing import Any

from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Comment, Reaction
from .services import invalidate_reaction_summary, invalidate_task_comment_count


@receiver(post_save, sender=Comment)
@receiver(post_delete, sender=Comment)
def reset_task_comment_count(sender: type[Comment], instance: Comment, **kwargs: Any) -> None:
    invalidate_task_comment_count(instance.task_id)


@receiver(post_save, sender=Reaction)
@receiver(post_delete, sender=Reaction)
def reset_reaction_summary(sender: type[Reaction], instance: Reaction, **kwargs: Any) -> None:
    invalidate_reaction_summary(instance.comment_id)

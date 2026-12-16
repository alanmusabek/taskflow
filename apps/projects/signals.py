from typing import Any

from django.db.models import Model
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.tasks.models import Task

from .models import Milestone
from .services import invalidate_project_stats


@receiver(post_save, sender=Task)
@receiver(post_delete, sender=Task)
@receiver(post_save, sender=Milestone)
@receiver(post_delete, sender=Milestone)
def reset_project_stats(sender: type[Model], instance: Any, **kwargs: Any) -> None:
    """A task or a milestone changed: the cached stats are old now."""
    invalidate_project_stats(instance.project_id)

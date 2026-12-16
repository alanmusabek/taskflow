from typing import Any

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.tasks.caches import TaskStatsCacheAccessor
from apps.tasks.models import Task
from apps.tasks.services import EVENT_TASK_CREATED, publish_task_event
from apps.tasks.tasks import send_task_assigned_email


@receiver(post_save, sender=Task)
def task_saved(sender: type[Task], instance: Task, created: bool, **kwargs: Any) -> None:
    """After every save (API, HTML form, admin): clear the stats, send events and emails."""
    TaskStatsCacheAccessor.delete_for_project(instance.project)

    if created:
        transaction.on_commit(lambda: publish_task_event(EVENT_TASK_CREATED, instance))

    # Task.save() updates _loaded_assignee_id only after this signal, so here it is the old one.
    old_assignee_id = getattr(instance, "_loaded_assignee_id", None)
    if instance.assignee_id and instance.assignee_id != old_assignee_id:
        task_id: int = instance.id
        transaction.on_commit(lambda: send_task_assigned_email.delay(task_id=task_id))


@receiver(post_delete, sender=Task)
def task_deleted(sender: type[Task], instance: Task, **kwargs: Any) -> None:
    """After every delete: clear the stats."""
    TaskStatsCacheAccessor.delete_for_project(instance.project)

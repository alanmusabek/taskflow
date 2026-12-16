"""Live events of the tasks app (Redis Pub/Sub, see `python manage.py listenevents`)."""

from apps.common.pubsub import publish_event
from apps.tasks.models import Task

EVENT_TASK_CREATED = "task.created"
EVENT_TASK_STATUS_CHANGED = "task.status_changed"


def publish_task_event(event: str, task: Task) -> None:
    """Send a live event about the task. A Redis error never breaks the request."""
    publish_event(
        event,
        {
            "task_id": task.pk,
            "title": task.title,
            "status": task.status,
            "project_id": task.project_id,
            "assignee_id": task.assignee_id,
        },
    )

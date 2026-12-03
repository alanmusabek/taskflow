import logging
from collections import defaultdict
from smtplib import SMTPException

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.tasks.models import Task, TaskStatus


logger = logging.getLogger(__name__)


@shared_task(
    name="send_task_assigned_email",
    autoretry_for=(SMTPException, ConnectionError),
    retry_backoff=True,
    max_retries=3,
)
def send_task_assigned_email(task_id: int) -> str:
    """Tell the assignee that a task was given to them."""
    task = Task.objects.select_related("assignee", "project").filter(id=task_id).first()
    if task is None or task.assignee is None:
        return "Skipped: no task or no assignee"

    send_mail(
        subject=f"New task: {task.title}",
        message=(
            f"Hello! The task '{task.title}' in the project "
            f"'{task.project.name}' is assigned to you."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[task.assignee.email],
    )
    return f"Assigned email sent to {task.assignee.email}"


@shared_task(name="send_overdue_tasks_digest")
def send_overdue_tasks_digest() -> str:
    """Every morning: send each user the list of their overdue tasks."""
    overdue_tasks = (
        Task.objects.filter(due_date__lt=timezone.localdate(), assignee__isnull=False)
        .exclude(status=TaskStatus.DONE)
        .select_related("assignee")
        .order_by("due_date")
    )

    titles_by_email: dict[str, list[str]] = defaultdict(list)
    for task in overdue_tasks:
        titles_by_email[task.assignee.email].append(f"{task.title} (due {task.due_date})")

    for email, titles in titles_by_email.items():
        send_mail(
            subject=f"You have {len(titles)} overdue task(s)",
            message="Overdue tasks:\n" + "\n".join(f"- {title}" for title in titles),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
        )
    logger.info("Overdue digest sent to %s user(s)", len(titles_by_email))
    return f"Digests sent: {len(titles_by_email)}"

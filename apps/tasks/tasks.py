import logging
from collections import defaultdict
from smtplib import SMTPException

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone, translation
from django.utils.translation import gettext, ngettext

from apps.tasks.models import Task, TaskStatus


logger = logging.getLogger(__name__)


@shared_task(
    name="send_task_assigned_email",
    autoretry_for=(SMTPException, ConnectionError),
    retry_backoff=True,
    max_retries=3,
)
def send_task_assigned_email(task_id: int) -> str:
    """Tell the assignee that a task was given to them, in their language."""
    task = Task.objects.select_related("assignee", "project").filter(id=task_id).first()
    if task is None or task.assignee is None:
        return "Skipped: no task or no assignee"

    with translation.override(task.assignee.preferred_language):
        subject = gettext("New task: %(title)s") % {"title": task.title}
        message = gettext(
            "Hello! The task '%(title)s' in the project '%(project)s' is assigned to you."
        ) % {"title": task.title, "project": task.project.name}

    send_mail(
        subject=subject,
        message=message,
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

    tasks_by_user = defaultdict(list)
    for task in overdue_tasks:
        tasks_by_user[task.assignee].append(task)

    for user, tasks in tasks_by_user.items():
        with translation.override(user.preferred_language):
            subject = ngettext(
                "You have %(count)d overdue task",
                "You have %(count)d overdue tasks",
                len(tasks),
            ) % {"count": len(tasks)}
            lines = [
                gettext("- %(title)s (due %(date)s)")
                % {"title": task.title, "date": task.due_date}
                for task in tasks
            ]
        send_mail(
            subject=subject,
            message="\n".join(lines),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
        )
    logger.info("Overdue digest sent to %s user(s)", len(tasks_by_user))
    return f"Digests sent: {len(tasks_by_user)}"

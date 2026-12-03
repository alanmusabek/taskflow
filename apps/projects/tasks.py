import csv
import io
from datetime import timedelta

from celery import shared_task
from django.core.mail import EmailMessage, send_mail
from django.utils import timezone

from .models import Project
from .services import get_project_members

OPEN_STATUSES = (Project.Status.PLANNING, Project.Status.ACTIVE)

@shared_task
def send_deadline_reminders(days: int = 3) -> int:
    """Every day: email owners whose project deadline is near."""
    today = timezone.localdate()
    projects = Project.objects.filter(
        status__in=OPEN_STATUSES,
        deadline__gte=today,
        deadline__lte=today + timedelta(days=days),
    ).select_related("owner")
    for project in projects:
        send_mail(
            subject=f"Deadline is near: {project.name}",
            message=f"Project \"{project.name}\" ends on {project.deadline}.",
            from_email=None,
            recipient_list=[project.owner.email],
        )
    return len(projects)


@shared_task
def notify_status_changed(project_id: int) -> int:
    """Email all project members that the status changed."""
    project = Project.objects.select_related("owner").get(pk=project_id)
    emails = sorted({member["email"] for member in get_project_members(project)})
    send_mail(
        subject=f"Status changed: {project.name}",
        message=f"Project \"{project.name}\" is now {project.get_status_display()}.",
        from_email=None,
        recipient_list=emails,
    )
    return len(emails)


@shared_task
def email_project_report(project_id: int, email: str) -> None:
    """Build a CSV file with project tasks and send it by email."""
    project = Project.objects.get(pk=project_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Task", "Status", "Priority", "Due date"])
    for task in project.tasks.all():
        writer.writerow([task.title, task.status, task.priority, task.due_date or ""])

    message = EmailMessage(
        subject=f"Report: {project.name}",
        body="The project report is attached.",
        to=[email],
    )
    message.attach(f"project_{project.pk}.csv", buffer.getvalue(), "text/csv")
    message.send()
import csv
import io
from datetime import timedelta

from celery import shared_task
from django.contrib.auth import get_user_model
from django.core.mail import EmailMessage, send_mail
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from .models import Project
from .services import get_project_members

OPEN_STATUSES = (Project.Status.PLANNING, Project.Status.ACTIVE)


@shared_task
def send_deadline_reminders(days: int = 3) -> int:
    """Every day: email owners whose project deadline is near."""
    today = timezone.localdate()
    projects = list(
        Project.objects.filter(
            status__in=OPEN_STATUSES,
            deadline__gte=today,
            deadline__lte=today + timedelta(days=days),
        ).select_related("owner")
    )
    for project in projects:
        with translation.override(project.owner.preferred_language):
            send_mail(
                subject=_("Deadline is near: %(name)s") % {"name": project.name},
                message=_("Project \"%(name)s\" ends on %(date)s.")
                % {"name": project.name, "date": project.deadline},
                from_email=None,
                recipient_list=[project.owner.email],
            )
    return len(projects)


@shared_task
def notify_status_changed(project_id: int) -> int:
    """Email every project member in their own language."""
    project = Project.objects.select_related("owner").get(pk=project_id)
    emails = {member["email"] for member in get_project_members(project)}
    users = list(get_user_model().objects.filter(email__in=emails))
    for user in users:
        with translation.override(user.preferred_language):
            send_mail(
                subject=_("Status changed: %(name)s") % {"name": project.name},
                message=_("Project \"%(name)s\" is now %(status)s.")
                % {"name": project.name, "status": project.get_status_display()},
                from_email=None,
                recipient_list=[user.email],
            )
    return len(users)


@shared_task
def email_project_report(project_id: int, email: str, language: str = "en") -> None:
    """Build a CSV file with project tasks and send it by email."""
    project = Project.objects.get(pk=project_id)
    with translation.override(language):
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow([_("Task"), _("Status"), _("Priority"), _("Due date")])
        for task in project.tasks.all():
            writer.writerow([task.title, task.status, task.priority, task.due_date or ""])

        message = EmailMessage(
            subject=_("Report: %(name)s") % {"name": project.name},
            body=_("The project report is attached."),
            to=[email],
        )
        message.attach(f"project_{project.pk}.csv", buffer.getvalue(), "text/csv")
        message.send()

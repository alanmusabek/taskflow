import logging
from collections import defaultdict
from datetime import datetime, timedelta
from smtplib import SMTPException

from celery import shared_task
from django.contrib.auth import get_user_model
from django.core.mail import send_mail
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from .models import TeamMeeting

logger = logging.getLogger(__name__)


def meeting_participants(meeting: TeamMeeting) -> list:
    user_ids = set(meeting.team.memberships.values_list("user_id", flat=True))
    user_ids.add(meeting.team.project.owner_id)
    return list(get_user_model().objects.filter(pk__in=user_ids, is_active=True))


@shared_task(
    autoretry_for=(SMTPException, ConnectionError),
    retry_backoff=True,
    max_retries=3,
)
def send_meeting_reminder(meeting_id: int, scheduled_at: str) -> int:
    meeting = (
        TeamMeeting.objects.select_related("team__project").filter(pk=meeting_id).first()
    )
    if meeting is None or meeting.scheduled_at != datetime.fromisoformat(scheduled_at):
        return 0
    users = meeting_participants(meeting)
    for user in users:
        with translation.override(user.preferred_language):
            send_mail(
                subject=_("Meeting soon: %(title)s") % {"title": meeting.title},
                message=_("The meeting \"%(title)s\" of the team %(team)s starts at %(time)s.")
                % {
                    "title": meeting.title,
                    "team": meeting.team.name,
                    "time": timezone.localtime(meeting.scheduled_at).strftime("%Y-%m-%d %H:%M"),
                },
                from_email=None,
                recipient_list=[user.email],
            )
    return len(users)


@shared_task
def send_daily_meetings_digest() -> int:
    start = timezone.now()
    meetings = TeamMeeting.objects.filter(
        scheduled_at__gte=start, scheduled_at__lt=start + timedelta(days=1)
    ).select_related("team__project")
    meetings_by_user: dict = defaultdict(list)
    for meeting in meetings:
        for user in meeting_participants(meeting):
            meetings_by_user[user].append(meeting)
    for user, user_meetings in meetings_by_user.items():
        with translation.override(user.preferred_language):
            lines = [
                _("- %(time)s %(title)s (%(team)s)")
                % {
                    "time": timezone.localtime(meeting.scheduled_at).strftime("%H:%M"),
                    "title": meeting.title,
                    "team": meeting.team.name,
                }
                for meeting in user_meetings
            ]
            send_mail(
                subject=_("Your meetings for today"),
                message="\n".join(lines),
                from_email=None,
                recipient_list=[user.email],
            )
    logger.info("Meetings digest sent to %s user(s)", len(meetings_by_user))
    return len(meetings_by_user)

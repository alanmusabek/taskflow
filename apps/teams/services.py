from datetime import timedelta
from typing import Any

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from apps.common.pubsub import publish_event

from .models import Membership, Team, TeamMeeting

REMINDER_BEFORE = timedelta(hours=1)

EVENT_TEAM_CREATED = "team.created"
EVENT_MEMBER_ADDED = "team.member_added"
EVENT_MEETING_CREATED = "team.meeting_created"


def is_project_owner(user: Any, team: Team) -> bool:
    return bool(user.is_superuser or team.project.owner_id == user.pk)


def is_team_member(user: Any, team: Team) -> bool:
    if is_project_owner(user, team):
        return True
    return Membership.objects.filter(team=team, user=user).exists()


def is_team_lead_or_owner(user: Any, team: Team) -> bool:
    if is_project_owner(user, team):
        return True
    return Membership.objects.filter(
        team=team, user=user, role=Membership.Role.LEAD
    ).exists()


def teams_for_user(user: Any) -> QuerySet[Team]:
    teams = Team.objects.select_related("project")
    if user.is_superuser:
        return teams
    my_team_ids = Membership.objects.filter(user=user).values("team_id")
    return teams.filter(Q(pk__in=my_team_ids) | Q(project__owner=user))


def teams_with_counts(teams: QuerySet[Team]) -> QuerySet[Team]:
    return teams.annotate(
        members_count=Count("membership", distinct=True),
        meetings_count=Count("meetings", distinct=True),
    )


def meetings_for_user(user: Any) -> QuerySet[TeamMeeting]:
    return TeamMeeting.objects.select_related("team__project", "created_by").filter(
        team__in=teams_for_user(user)
    )


def reminder_time(meeting: TeamMeeting) -> Any:
    return max(meeting.scheduled_at - REMINDER_BEFORE, timezone.now())


def publish_team_event(event: str, team: Team, **extra: Any) -> None:
    publish_event(event, {"team_id": team.pk, "project_id": team.project_id, **extra})

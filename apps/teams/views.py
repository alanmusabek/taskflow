
from django.db import transaction
from django.db.models import Q, QuerySet
from django.shortcuts import get_object_or_404

from rest_framework.exceptions import PermissionDenied
from rest_framework.serializers import BaseSerializer
from rest_framework.viewsets import ModelViewSet

from apps.teams.models import TeamMeeting, Membership, Team
from apps.teams.permissions import (
    CanManageTeamMeetingPermission,
    IsTeamMemberReadOnly,
    IsTeamLeadOrProjectOwner,
)
from apps.teams.serializers import (
    TeamSerializer,
    MembershipSerializer,
    TeamMeetingSerializer,
)


class TeamViewSet(ModelViewSet):
    serializer_class = TeamSerializer

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [IsTeamMemberReadOnly()]

        return [IsTeamLeadOrProjectOwner()]

    def get_queryset(self) -> QuerySet[Team]:
        teams = Team.objects.select_related("project")
        user = self.request.user

        if user.is_superuser:
            return teams

        user_teams = Membership.objects.filter(
            user=user
        ).values_list("team_id", flat=True)

        return teams.filter(
            Q(id__in=user_teams) | Q(project__owner=user)
        ).distinct()

    def perform_create(self, serializer):
        project = serializer.validated_data["project"]
        user = self.request.user

        if not (user.is_superuser or project.owner_id == user.id):
            raise PermissionDenied(
                "Only the project owner can create a team."
            )

        with transaction.atomic():
            team = serializer.save()

            Membership.objects.create(
                team=team,
                user=user,
                role=Membership.ROLE_LEAD
            )


class MembershipViewSet(ModelViewSet):
    serializer_class = MembershipSerializer

    def get_permissions(self):
        if self.request.method in ("GET", "HEAD", "OPTIONS"):
            return [IsTeamMemberReadOnly()]

        return [IsTeamLeadOrProjectOwner()]

    def get_queryset(self) -> QuerySet[Membership]:
        memberships = Membership.objects.select_related(
            "team__project",
            "user"
        )

        user = self.request.user

        if user.is_superuser:
            return memberships

        user_teams = Membership.objects.filter(
            user=user
        ).values_list("team_id", flat=True)

        memberships = memberships.filter(
            Q(team_id__in=user_teams) |
            Q(team__project__owner=user)
        )

        team_pk = self.kwargs.get("team_pk")

        if team_pk:
            memberships = memberships.filter(team_id=team_pk)

        return memberships.distinct()

    def perform_create(self, serializer):
        team = get_object_or_404(
            Team,
            pk=self.kwargs.get("team_pk")
        )

        user = self.request.user

        is_owner = team.project.owner_id == user.id

        is_lead = Membership.objects.filter(
            team=team,
            user=user,
            role=Membership.ROLE_LEAD
        ).exists()

        if not (user.is_superuser or is_owner or is_lead):
            raise PermissionDenied(
                "Only the team lead or project owner can add members."
            )

        serializer.save(team=team)


class TeamMeetingViewSet(ModelViewSet):
    serializer_class = TeamMeetingSerializer
    permission_classes = [CanManageTeamMeetingPermission]

    def get_queryset(self) -> QuerySet[TeamMeeting]:
        meetings = TeamMeeting.objects.select_related(
            "team__project"
        )

        user = self.request.user

        if user.is_superuser:
            return meetings

        user_teams = Membership.objects.filter(
            user=user
        ).values_list("team_id", flat=True)

        return meetings.filter(
            Q(team_id__in=user_teams) |
            Q(team__project__owner=user)
        ).distinct()

    def perform_create(self, serializer: BaseSerializer) -> None:
        team = serializer.validated_data["team"]
        user = self.request.user

        is_owner = team.project.owner_id == user.id

        is_lead = Membership.objects.filter(
            team=team,
            user=user,
            role=Membership.ROLE_LEAD
        ).exists()

        if not (user.is_superuser or is_owner or is_lead):
            raise PermissionDenied(
                "Only the team lead or project owner can create meetings."
            )

        serializer.save(created_by=user)

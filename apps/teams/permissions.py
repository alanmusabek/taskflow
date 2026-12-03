
from rest_framework.permissions import BasePermission, SAFE_METHODS

from apps.teams.models import Team, TeamMeeting, Membership


def get_team(obj):
    if isinstance(obj, Team):
        return obj

    if isinstance(obj, TeamMeeting):
        return obj.team

    if isinstance(obj, Membership):
        return obj.team

    return None


class IsTeamMemberReadOnly(BasePermission):

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method not in SAFE_METHODS:
            return False

        team = get_team(obj)

        if team is None:
            return False

        return Membership.objects.filter(
            team=team,
            user=request.user
        ).exists()


class IsProjectOwnerForTeam(BasePermission):

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        team = get_team(obj)

        if team is None:
            return False

        return team.project.owner_id == request.user.id


class IsTeamLeadOrProjectOwner(BasePermission):

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        team = get_team(obj)

        if team is None:
            return False

        if team.project.owner_id == request.user.id:
            return True

        return Membership.objects.filter(
            team=team,
            user=request.user,
            role=Membership.ROLE_LEAD
        ).exists()


class CanManageTeamMeetingPermission(BasePermission):

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        team = obj.team

        if team.project.owner_id == request.user.id:
            return True

        membership = Membership.objects.filter(
            team=team,
            user=request.user
        )

        if request.method in SAFE_METHODS:
            return membership.exists()

        return membership.filter(
            role=Membership.ROLE_LEAD
        ).exists()

from typing import Any, Optional

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request as DRFRequest

from .models import Membership, Team, TeamMeeting
from .services import is_team_lead_or_owner, is_team_member


def get_team(obj: Any) -> Optional[Team]:
    if isinstance(obj, Team):
        return obj
    if isinstance(obj, (Membership, TeamMeeting)):
        return obj.team
    return None


class IsTeamMemberOrLeadCanChange(BasePermission):
    message = _("Only the team lead or the project owner can do this.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Any) -> bool:
        team = get_team(obj)
        if team is None:
            return False
        if request.method in SAFE_METHODS:
            return is_team_member(request.user, team)
        return is_team_lead_or_owner(request.user, team)

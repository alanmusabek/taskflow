from typing import Any

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request as DRFRequest

from apps.teams.models import Membership

from .models import Project


def is_project_owner(user: Any, project: Project) -> bool:
    """The owner or a staff user may change the project and its items."""
    return bool(user.is_staff or project.owner_id == user.pk)


class IsProjectOwnerOrMemberReadOnly(BasePermission):
    """
    Read: the owner, staff and members of the project teams.
    Change and delete: only the owner or staff.
    """

    message = _("Only the project owner can change this project.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Project) -> bool:
        if is_project_owner(request.user, obj):
            return True
        if request.method not in SAFE_METHODS:
            return False
        return Membership.objects.filter(team__project=obj, user=request.user).exists()


class IsProjectItemOwnerOrReadOnly(BasePermission):
    """Milestones and links: members can read, only the project owner can change."""

    message = _("Only the project owner can do this.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Any) -> bool:
        if request.method in SAFE_METHODS:
            return True
        return is_project_owner(request.user, obj.project)

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.teams.models import Membership

class IsProjectMemberReadOnly(BasePermission):
    """Team members of the project can only reat it."""

    message = _("Project members can only read this project.")

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        if request.method not in SAFE_METHODS:
            return False
        return Membership.objects.filter(team__project=obj, user=request.user).exists()

class IsProjectOwnerOrStaff(BasePermission):
    """Only the project owner staff can update and delete."""

    message = _("Only the project owner can change this project.")

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        return obj.owner_id == request.user.pk or request.user.is_staff
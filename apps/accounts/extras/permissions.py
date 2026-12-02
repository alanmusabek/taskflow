from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission


class IsOwnerOrStaff(BasePermission):
    """
    has_permission:        only logged-in users.
    has_object_permission: a user works only with their own profile and
                           notifications; staff can work with all of them.
    """

    message = _("You can only access your own data.")

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        return obj.user_id == request.user.pk or request.user.is_staff


class CanCreateNotification(BasePermission):
    """Only staff create notifications by hand; the system uses notify()."""

    message = _("Only staff can create notifications.")

    def has_permission(self, request, view) -> bool:
        if view.action == "create":
            return request.user.is_staff
        return True

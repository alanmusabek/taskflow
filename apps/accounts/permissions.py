from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission


class IsAccountOwnerOrAdmin(BasePermission):
    """
    has_permission:        only logged-in users can use the endpoint.
    has_object_permission: a user can manage only their own account;
                           staff can manage every account.
    """

    message = _("You can only manage your own account.")

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        return obj == request.user or request.user.is_staff

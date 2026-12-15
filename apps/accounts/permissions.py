from typing import Any

from django.db.models import Model
from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import BasePermission
from rest_framework.request import Request as DRFRequest

from .models import User


class IsAccountOwnerOrAdmin(BasePermission):
    """
    has_permission:        only logged-in users can use the endpoint.
    has_object_permission: a user manages only their own account;
                           staff manage every account.
    """

    message = _("You can only manage your own account.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: User) -> bool:
        return obj == request.user or request.user.is_staff


class IsOwnerOrStaff(BasePermission):
    """
    has_permission:        only logged-in users.
    has_object_permission: a user works only with their own profile and
                           notifications; staff work with all of them.
    """

    message = _("You can only access your own data.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Model) -> bool:
        return obj.user_id == request.user.pk or request.user.is_staff


class CanCreateNotification(BasePermission):
    """Only staff create notifications by hand; the system uses notify()."""

    message = _("Only staff can create notifications.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        if getattr(view, "action", None) == "create":
            return bool(request.user and request.user.is_staff)
        return True

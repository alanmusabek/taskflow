from typing import Any, Optional

from django.utils.translation import gettext_lazy as _
from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request as DRFRequest

from apps.tasks.models import Task

from .access import can_access_task, can_modify_comment


class IsTaskParticipant(BasePermission):
    """
    has_permission:        logged-in users; when creating a comment the user
                           must take part in the task's project.
    has_object_permission: the user must take part in the comment's project.
    """

    message = _("You are not a participant of this project.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        if not (request.user and request.user.is_authenticated):
            return False

        if view.action == "create":
            task = Task.objects.select_related("project").filter(
                pk=_as_int(request.data.get("task"))
            ).first()
            # A missing task is reported by the serializer (400).
            return task is None or can_access_task(request.user, task)

        return True

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Any) -> bool:
        return can_access_task(request.user, obj.task)


class IsAuthorOrProjectAdmin(BasePermission):
    """Editing and deleting a comment: only its author or a project admin.

    Reading and reacting stay open to every participant of the project.
    """

    message = _("Only the author or a project admin can change this comment.")

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Any) -> bool:
        if request.method in SAFE_METHODS:
            return True
        if view.action not in ("update", "partial_update", "destroy"):
            return True
        return can_modify_comment(request.user, obj)


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None

from typing import Any

from django.utils.translation import gettext_lazy

from rest_framework.permissions import SAFE_METHODS, BasePermission
from rest_framework.request import Request as DRFRequest

from apps.tasks.access import can_access_project, can_manage_task
from apps.tasks.models import Label, Task, TimeEntry


class CanManageTask(BasePermission):
    """
    has_permission:        only logged-in users.
    has_object_permission: read - any participant of the project,
                           change - creator, assignee, project owner or superuser.
    """

    message = gettext_lazy("Permission denied! You can't change this task.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        """Only logged-in users can use the endpoint."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Task) -> bool:
        """Returns True if the user may do this with the task."""
        if request.method in SAFE_METHODS:
            return can_access_project(request.user, obj.project)
        return can_manage_task(request.user, obj)


class IsProjectOwnerOrReadOnly(BasePermission):
    """
    has_permission:        only logged-in users.
    has_object_permission: read - any participant of the project,
                           change - only the project owner or superuser.
    """

    message = gettext_lazy("Permission denied! Only the project owner can change labels.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        """Only logged-in users can use the endpoint."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: Label) -> bool:
        """Returns True if the user may do this with the label."""
        if request.method in SAFE_METHODS:
            return can_access_project(request.user, obj.project)
        return bool(
            request.user.is_superuser
            or obj.project.owner_id == request.user.id
        )


class IsTimeEntryAuthor(BasePermission):
    """
    has_permission:        only logged-in users.
    has_object_permission: read - any participant of the project,
                           change - the author of the entry, project owner or superuser.
    """

    message = gettext_lazy("Permission denied! This time entry is not yours.")

    def has_permission(self, request: DRFRequest, view: Any) -> bool:
        """Only logged-in users can use the endpoint."""
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request: DRFRequest, view: Any, obj: TimeEntry) -> bool:
        """Returns True if the user may do this with the time entry."""
        project = obj.task.project
        if request.method in SAFE_METHODS:
            return can_access_project(request.user, project)
        return bool(
            request.user.is_superuser
            or obj.user_id == request.user.id
            or project.owner_id == request.user.id
        )

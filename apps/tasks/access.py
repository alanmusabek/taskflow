"""Single source of truth for who may see and manage tasks."""

from typing import TYPE_CHECKING

from django.db.models import Q, QuerySet

from apps.accounts.models import User
from apps.projects.models import Project
from apps.teams.models import Membership

if TYPE_CHECKING:
    # Only for type hints: models.py imports this file, so a normal import would be circular.
    from apps.tasks.models import Task


def projects_for_user(user: User) -> QuerySet[Project]:
    """Projects that the user may see: all for a superuser, else own and team ones."""
    if user.is_superuser:
        return Project.objects.all()

    return Project.objects.filter(
        Q(owner=user) | Q(team__membership__user=user)
    ).distinct()


def is_project_participant(project: Project, user_id: int) -> bool:
    """The user owns the project or belongs to one of its teams."""
    if project.owner_id == user_id:
        return True

    return Membership.objects.filter(
        team__project=project,
        user_id=user_id,
    ).exists()


def can_access_project(user: User, project: Project) -> bool:
    """Owner, superuser or a member of one of the project's teams."""
    if user.is_superuser:
        return True

    return is_project_participant(project, user.pk)


def can_manage_task(user: User, task: "Task") -> bool:
    """Edit/delete: creator, assignee, project owner or superuser."""
    return (
        user.is_superuser
        or task.project.owner_id == user.pk
        or task.created_by_id == user.pk
        or task.assignee_id == user.pk
    )

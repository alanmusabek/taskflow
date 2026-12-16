from typing import Any

from django.core.cache import cache
from django.db.models import Count, Q, QuerySet

from apps.common.pubsub import publish_event
from apps.tasks.models import TaskStatus
from apps.teams.models import Membership

from .models import Project

STATS_TIMEOUT = 5 * 60  # 5 minutes

# Names of the Pub/Sub events of this app (python manage.py listenevents).
EVENT_PROJECT_CREATED = "project.created"
EVENT_PROJECT_STATUS_CHANGED = "project.status_changed"


def visible_projects(user: Any) -> QuerySet[Project]:
    """Staff see all projects. Others see own projects and projects of their teams."""
    if user.is_staff:
        return Project.objects.all()
    team_projects = Membership.objects.filter(user=user).values("team__project")
    return Project.objects.filter(Q(owner=user) | Q(pk__in=team_projects))


def projects_with_counts(projects: QuerySet[Project]) -> QuerySet[Project]:
    """
    Add tasks_count and members_count to every project with one SQL query.

    distinct=True: two JOINs (tasks and team members) multiply the rows,
    without it the numbers would be wrong.
    """
    return projects.select_related("owner").annotate(
        tasks_count=Count("tasks", distinct=True),
        members_count=Count("team__membership__user", distinct=True),
    )


def stats_key(project_id: int) -> str:
    return f"projects:{project_id}:stats"


def get_project_stats(project: Project) -> dict[str, Any]:
    """Counting is slow, so keep the numbers in Redis for 5 minutes."""
    stats = cache.get(stats_key(project.pk))
    if stats is not None:
        return stats

    tasks = dict(
        project.tasks.order_by().values_list("status").annotate(total=Count("id"))
    )
    milestones = project.milestones.aggregate(
        total=Count("id"), done=Count("id", filter=Q(is_completed=True))
    )
    tasks_total = sum(tasks.values())
    tasks_done = tasks.get(TaskStatus.DONE, 0)
    stats = {
        "tasks_total": tasks_total,
        "tasks_by_status": tasks,
        "milestone_total": milestones["total"],
        "milestone_done": milestones["done"],
        "progress": round(tasks_done * 100 / tasks_total) if tasks_total else 0,
    }
    cache.set(stats_key(project.pk), stats, STATS_TIMEOUT)
    return stats


def invalidate_project_stats(project_id: int) -> None:
    cache.delete(stats_key(project_id))


def get_project_members(project: Project) -> list[dict[str, Any]]:
    """The owner and all members of the project teams."""
    members = [
        {"id": project.owner_id, "email": project.owner.email, "role": "owner", "team": None}
    ]
    memberships = Membership.objects.filter(team__project=project).select_related("user", "team")
    for membership in memberships:
        members.append({
            "id": membership.user_id,
            "email": membership.user.email,
            "role": membership.role,
            "team": membership.team.name,
        })
    return members


def publish_project_event(event: str, project: Project) -> None:
    """Send a live event about the project to Redis Pub/Sub."""
    publish_event(
        event,
        {
            "project_id": project.pk,
            "name": project.name,
            "status": project.status,
            "owner_id": project.owner_id,
        },
    )

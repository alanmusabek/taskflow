from django.db.models import Count, Q
from django.core.cache import cache

from apps.tasks.models import TaskStatus
from apps.teams.models import Membership

from .models import Project

STATS_TIMEOUT = 5 * 60 # 5 minutes

def visible_projects(user):
    """Staff see all projects. Others see own projects and projects of their teams."""
    if user.is_staff:
        return Project.objects.all()
    team_project = Membership.objects.filter(user=user).values("team__project")
    return Project.objects.filter(Q(owner=user) | Q(pk__in=team_project))

def stats_key(project_id) -> str:
    return f"projects:{project_id}:stats"

def get_project_stats(project) -> dict:
    """Counting is slow, so keep the numbers in Redis for 5 minutes"""
    stats = cache.get(stats_key(project.pk))
    if stats is None:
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

def invalidate_project_stats(project_id) -> None:
    cache.delete(stats_key(project_id))

def get_project_members(project) -> list:
    """The owner and all members of the project teams."""
    members = [{"id": project.owner_id, "email": project.owner.email, "role": "owner", "team": None}]
    memberships = Membership.objects.filter(team__project=project).select_related("user", "team")
    for membership in memberships:
        members.append({
            "id": membership.user_id,
            "email": membership.user.email,
            "role": membership.role,
            "team": membership.team.name,
        })
    return members
from django.db.models import Q

from apps.teams.models import Membership

from .models import Project

def visible_projects(user):
    """Staff see all projects. Others see own projects and projects of their teams."""
    if user.is_staff:
        return Project.objects.all()
    team_project = Membership.objects.filter(user=user).values("team__project")
    return Project.objects.filter(Q(owner=user) | Q(pk__in=team_project))
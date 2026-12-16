"""
URLs of the project.

The API of every app has a version: /api/<app>/v1/...
Log in with POST /api/accounts/v1/auth/login (only verified emails).
"""

from decouple import config
from django.contrib import admin
from django.urls import include, path


# The admin address comes from .env, so it is not the well-known /admin/.
ADMIN_URL: str = config("ADMIN_URL", default="admin/", cast=str)
assert ADMIN_URL.endswith("/"), "ADMIN_URL must end with a slash, for example custom_admin/"

urlpatterns = [
    path(ADMIN_URL, admin.site.urls),
    # Pages with templates
    path("projects/", include("apps.projects.urls")),
    path("tasks/", include("apps.tasks.urls")),
    # REST API
    path("api/accounts/", include("apps.accounts.urls")),
    path("api/projects/", include("apps.projects.api_urls")),
    path("api/teams/", include("apps.teams.urls")),
    path("api/tasks/", include("apps.tasks.api_urls")),
    path("api/comments/", include("apps.comments.urls")),
]

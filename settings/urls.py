from django.contrib import admin
from django.urls import include, path

from django.urls import path, include

from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/accounts/", include("apps.accounts.urls")),
    path("api/accounts/", include("apps.accounts.extras.urls")),
    path("projects/", include("apps.projects.urls")),
    path("tasks/", include("apps.tasks.urls")),

    path("comments/", include("apps.comments.urls")),
    path("api/comments/", include("apps.comments.urls")),
    path("api/", include("apps.projects.api_urls")),
    path("api/tasks/", include("apps.tasks.api_urls")),
    path("api/teams/", include("apps.teams.urls")),
    path("api/token/", TokenObtainPairView.as_view(), name="token_obtain_pair"),
    path("api/token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
]



from django.urls import path, include
from rest_framework.routers import DefaultRouter


from apps.teams.views import (
    TeamViewSet,
    MembershipViewSet,
    TeamMeetingViewSet,
)

router = DefaultRouter()

router.register("", TeamViewSet, basename="team")
router.register("meetings", TeamMeetingViewSet, basename="meeting")

membership_list = MembershipViewSet.as_view({
    "get": "list",
    "post": "create",
})

membership_detail = MembershipViewSet.as_view({
    "get": "retrieve",
    "put": "update",
    "patch": "partial_update",
    "delete": "destroy",
})

urlpatterns = [
    path("<int:team_pk>/members/", membership_list, name="team-members"),
    path(
        "<int:team_pk>/members/<int:pk>/",
        membership_detail,
        name="team-member-detail",
    ),
    path("", include(router.urls)),
]

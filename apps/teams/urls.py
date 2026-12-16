from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import TeamMeetingViewSet, TeamViewSet

router = DefaultRouter(trailing_slash=False)
router.register(prefix="teams", viewset=TeamViewSet, basename="team")
router.register(prefix="meetings", viewset=TeamMeetingViewSet, basename="meeting")

urlpatterns = [
    path("v1/", include(router.urls)),
]

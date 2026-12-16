from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .api_views import MilestoneViewSet, ProjectLinkViewSet, ProjectViewSet

router = DefaultRouter(trailing_slash=False)
router.register(prefix="projects", viewset=ProjectViewSet, basename="project")
router.register(prefix="milestones", viewset=MilestoneViewSet, basename="milestone")
router.register(prefix="project-links", viewset=ProjectLinkViewSet, basename="project-link")

urlpatterns = [
    path("v1/", include(router.urls)),
]

from rest_framework.routers import SimpleRouter

from .api_views import MilestoneViewSet, ProjectLinkViewSet, ProjectViewset

router = SimpleRouter()
router.register("projects", ProjectViewset, basename="project")
router.register("milestones", MilestoneViewSet, basename="milestone")
router.register("project-links", ProjectLinkViewSet, basename="project-link")

urlpatterns = router.urls
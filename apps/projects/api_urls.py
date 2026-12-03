from rest_framework.routers import SimpleRouter

from .api_views import ProjectViewset

router = SimpleRouter()
router.register("projects", ProjectViewset, basename="project")

urlpatterns = router.urls
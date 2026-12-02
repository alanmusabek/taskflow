from rest_framework.routers import SimpleRouter

from .views import NotificationViewSet, ProfileViewSet

router = SimpleRouter()
router.register("profiles", ProfileViewSet, basename="profile")
router.register("notifications", NotificationViewSet, basename="notification")

urlpatterns = router.urls

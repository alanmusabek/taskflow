from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import AuthViewSet, NotificationViewSet, ProfileViewSet, UserViewSet


router = DefaultRouter(trailing_slash=False)
router.register(prefix="auth", viewset=AuthViewSet, basename="auth")
router.register(prefix="users", viewset=UserViewSet, basename="user")
router.register(prefix="profiles", viewset=ProfileViewSet, basename="profile")
router.register(prefix="notifications", viewset=NotificationViewSet, basename="notification")

urlpatterns = [
    path("v1/", include(router.urls)),
]

from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import CommentViewSet

app_name = "comments"

router = DefaultRouter(trailing_slash=False)
router.register(prefix="comments", viewset=CommentViewSet, basename="comment")

urlpatterns = [
    path("v1/", include(router.urls)),
]

from django.urls import include, path

from rest_framework.routers import DefaultRouter

from apps.tasks.viewsets import LabelViewSet, TaskViewSet, TimeEntryViewSet


router = DefaultRouter(trailing_slash=False)

router.register(prefix="tasks", viewset=TaskViewSet, basename="task")
router.register(prefix="labels", viewset=LabelViewSet, basename="label")
router.register(prefix="time-entries", viewset=TimeEntryViewSet, basename="timeentry")

urlpatterns = [
    path("v1/", include(router.urls)),
]

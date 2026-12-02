from django.shortcuts import get_object_or_404
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Notification, Profile
from apps.common.ratelimit import rate_limit

from .permissions import CanCreateNotification, IsOwnerOrStaff
from .serializers import (
    NotificationReadSerializer,
    NotificationSerializer,
    ProfileSerializer,
)
from .services import get_unread_count, invalidate_unread_count


class ProfileViewSet(viewsets.ModelViewSet):
    """
    POST   /profiles/       create my profile (one per user)
    GET    /profiles/       list (staff: all, user: own)
    GET    /profiles/{id}/  retrieve
    PATCH  /profiles/{id}/  update
    DELETE /profiles/{id}/  delete
    GET    /profiles/me/    my profile
    """

    serializer_class = ProfileSerializer
    permission_classes = [IsOwnerOrStaff]
    http_method_names = ["get", "post", "patch", "delete"]
    search_fields = ("user__email", "position")

    def get_queryset(self):
        queryset = Profile.objects.select_related("user").order_by("id")
        if self.request.user.is_staff:
            return queryset
        return queryset.filter(user=self.request.user)

    @rate_limit(scope="user", rate="10/m")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=["get"])
    def me(self, request):
        profile = get_object_or_404(Profile, user=request.user)
        return Response(self.get_serializer(profile).data)


class NotificationViewSet(viewsets.ModelViewSet):
    """
    POST   /notifications/                 create (staff only)
    GET    /notifications/?is_read=false   my notifications
    GET    /notifications/{id}/            retrieve
    PATCH  /notifications/{id}/            mark as read / unread
    DELETE /notifications/{id}/            delete
    GET    /notifications/unread-count/    number of unread (cached in Redis)
    POST   /notifications/mark-all-read/   mark all as read
    """

    permission_classes = [IsOwnerOrStaff, CanCreateNotification]
    http_method_names = ["get", "post", "patch", "delete"]
    filterset_fields = ("is_read",)

    def get_queryset(self):
        queryset = Notification.objects.order_by("-created_at")
        if self.request.user.is_staff:
            return queryset
        return queryset.filter(user=self.request.user)

    def get_serializer_class(self):
        if self.action == "partial_update" and not self.request.user.is_staff:
            return NotificationReadSerializer
        return NotificationSerializer

    @rate_limit(scope="user", rate="20/m")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="unread-count")
    def unread_count(self, request):
        return Response({"unread": get_unread_count(request.user.pk)})

    @action(detail=False, methods=["post"], url_path="mark-all-read")
    def mark_all_read(self, request):
        updated = Notification.objects.filter(
            user=request.user, is_read=False
        ).update(is_read=True)
        # update() skips signals, so reset the cached number here.
        invalidate_unread_count(request.user.pk)
        return Response({"updated": updated})

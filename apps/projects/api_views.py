from django.db.models.deletion import ProtectedError
from django.utils.translation import gettext_lazy as _
from rest_framework import status, viewsets
from rest_framework.response import Response

from .serializers import ProjectSerializer
from .services import visible_projects

class ProjectViewset(viewsets.ModelViewSet):
    serializer_class = ProjectSerializer
    filterset_fields = ("status",)
    search_fields = ("name", "description")
    ordering_fields = ("created_at", "deadline", "name")

    def get_queryset(self):
        projects = visible_projects(self.request.user)
        return projects.select_related("owner").order_by("_created_at")

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user)

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {"detail": _("Delete the tasks of this project first.")},
                status=status.HTTP_400_BAD_REQUEST,
            )
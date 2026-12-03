from django.db.models.deletion import ProtectedError
from django.utils.translation import gettext_lazy as _
from rest_framework import status, viewsets
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied

from .serializers import MilestoneSerializer, ProjectLinkSerializer, ProjectSerializer
from .services import visible_projects

class ProjectViewset(viewsets.ModelViewSet):
    serializer_class = ProjectSerializer
    filterset_fields = ("status",)
    search_fields = ("name", "description")
    ordering_fields = ("created_at", "deadline", "name")

    def get_queryset(self):
        projects = visible_projects(self.request.user)
        return projects.select_related("owner").order_by("-created_at")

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

class ProjectItemViewSet(viewsets.ModelViewSet):
    """Members can read. Only the project owner can change."""

    def get_queryset(self):
        model = self.serializer_class.Meta.model
        projects = visible_projects(self.request.user)
        return model.objects.filter(project__in=projects)

    def check_owner(self, project) -> None:
        if project.owner_id != self.request.user.pk:
            raise PermissionDenied(_("Only the project owner can do this."))

    def perform_create(self, serializer):
        self.check_owner(serializer.validated_data["project"])
        serializer.save()

    def perform_update(self, serializer):
        self.check_owner(serializer.instance.project)
        self.check_owner(serializer.validated_data.get("project", serializer.instance.project))
        serializer.save()

    def perform_destroy(self, instance):
        self.check_owner(instance.project)
        instance.delete()

class MilestoneViewSet(ProjectItemViewSet):
    serializer_class = MilestoneSerializer
    filterset_fields = ("project", "is_completed")

class ProjectLinkViewSet(ProjectItemViewSet):
    serializer_class = ProjectLinkSerializer
    filterset_fields = ("project",)

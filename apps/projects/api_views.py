from django.db.models.deletion import ProtectedError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import status, viewsets
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from rest_framework.decorators import action

from apps.common.ratelimit import rate_limit
from apps.tasks.models import TaskStatus

from .serializers import MilestoneSerializer, ProjectLinkSerializer, ProjectSerializer
from .serializers import ProjectStatusSerializer, TransferOwnershipSerializer
from .services import visible_projects, get_project_members, get_project_stats
from .tasks import email_project_report, notify_status_changed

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

    def check_owner(self, project) -> None:
        user = self.request.user
        if project.owner_id != user.pk and not user.is_staff:
            raise PermissionDenied(_("Only the project owner can do this."))

    @rate_limit(scope="user", rate="10/m")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @action(detail=True, methods=["get"])
    @rate_limit(scope="user", rate="30/m")
    def stats(self, request, pk=None):
        return Response(get_project_stats(self.get_object()))

    @action(detail=True, methods=["get"])
    @rate_limit(scope="user", rate="10/m")
    def report(self, request, pk=None):
        project = self.get_object()
        today = timezone.localdate()
        overdue = project.tasks.filter(due_date__lt=today).exclude(status=TaskStatus.DONE)
        open_milestones = project.milestones.filter(is_completed=False)
        return Response({
            "project": ProjectSerializer(project).data,
            "stats": get_project_stats(project),
            "overdue_tasks": list(overdue.values("id", "title", "due_date")),
            "open_milestones": list(open_milestones.values("id", "title", "due_date")),
        })

    @action(detail=True, methods=["get"])
    def members(self, request, pk=None):
        return Response(get_project_members(self.get_object()))

    @action(detail=True, methods=["post"], url_path="change-status")
    def change_status(self, request, pk=None):
        project = self.get_object()
        self.check_owner(project)
        serializer = ProjectStatusSerializer(project, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        transaction.on_commit(lambda: notify_status_changed.delay(project.pk))
        return Response(ProjectSerializer(project).data)

    @action(detail=True, methods=["post"], url_path="transfer-ownership")
    def transfer_ownership(self, request, pk=None):
        project = self.get_object()
        self.check_owner(project)
        serializer = TransferOwnershipSerializer(data=request.data, context={"project": project})
        serializer.is_valid(raise_exception=True)
        project.owner = serializer.validated_data["user"]
        project.save()
        return Response(ProjectSerializer(project).data)

    @action(detail=True, methods=["post"], url_path="email-report")
    @rate_limit(scope="user", rate="5/m")
    def email_report(self, request, pk = None):
        project = self.get_object()
        email = request.user.email
        transaction.on_commit(lambda: email_project_report.delay(project.pk, email))
        return Response(
            {"detail": _("The report will be sent to your email.")},
            status=status.HTTP_202_ACCEPTED,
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

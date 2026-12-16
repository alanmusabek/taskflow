from datetime import date
from typing import Any, Optional

from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.accounts.serializers import UserShortSerializer
from apps.teams.models import Membership

from .models import Milestone, Project, ProjectLink

User = get_user_model()

ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    Project.Status.PLANNING: (Project.Status.ACTIVE, Project.Status.CANCELLED),
    Project.Status.ACTIVE: (Project.Status.COMPLETED, Project.Status.CANCELLED),
    Project.Status.COMPLETED: (),
    Project.Status.CANCELLED: (Project.Status.PLANNING,),
}


# ----------------------------------------------
# Project
#
class ProjectListSerializer(serializers.ModelSerializer):
    """GET /projects: short data, the owner inside, numbers from annotate()."""

    owner = UserShortSerializer(read_only=True)
    tasks_count = serializers.IntegerField(read_only=True)
    members_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Project
        fields = (
            "id", "name", "status", "deadline", "owner",
            "tasks_count", "members_count", "created_at",
        )
        read_only_fields = fields


class ProjectDetailSerializer(ProjectListSerializer):
    """GET /projects/<id>: everything about one project."""

    milestones = serializers.SerializerMethodField()
    links = serializers.SerializerMethodField()

    class Meta(ProjectListSerializer.Meta):
        fields = (
            "id", "name", "description", "status", "deadline", "owner",
            "tasks_count", "members_count", "milestones", "links",
            "created_at", "updated_at",
        )
        read_only_fields = fields

    def get_milestones(self, obj: Project) -> list[dict[str, Any]]:
        return MilestoneListSerializer(obj.milestones.all(), many=True).data

    def get_links(self, obj: Project) -> list[dict[str, Any]]:
        return ProjectLinkListSerializer(obj.links.all(), many=True).data


class ProjectQuerySerializer(serializers.Serializer):
    """Filters of GET /projects: ?status=Active&search=flow&ordering=-deadline."""

    ORDERING_FIELDS = ("created_at", "-created_at", "deadline", "-deadline", "name", "-name")

    status = serializers.ChoiceField(choices=Project.Status.choices, required=False)
    search = serializers.CharField(required=False, max_length=100)
    ordering = serializers.ChoiceField(choices=ORDERING_FIELDS, required=False)


class DeadlineMixin:
    """The deadline cannot be earlier than the creation date."""

    instance: Optional[Project]

    def validate_deadline(self, value: Optional[date]) -> Optional[date]:
        if value is None:
            return value
        if self.instance is None:
            start = timezone.localdate()
        else:
            start = timezone.localdate(self.instance.created_at)
        if value < start:
            raise serializers.ValidationError(
                _("Deadline cannot be earlier than creation date.")
            )
        return value


class ProjectCreateSerializer(DeadlineMixin, serializers.ModelSerializer):
    """POST /projects: the owner is the current user, the status is Planning."""

    class Meta:
        model = Project
        fields = ("name", "description", "deadline")


class ProjectUpdateSerializer(DeadlineMixin, serializers.ModelSerializer):
    """PATCH /projects/<id>: the status has its own endpoint."""

    class Meta:
        model = Project
        fields = ("name", "description", "deadline")


class ProjectStatusSerializer(serializers.ModelSerializer):
    """POST /projects/<id>/change-status: only allowed transitions."""

    class Meta:
        model = Project
        fields = ("status",)

    def validate_status(self, value: str) -> str:
        if value not in ALLOWED_TRANSITIONS[self.instance.status]:
            raise serializers.ValidationError(
                _("Cannot change status from %(old)s to %(new)s.")
                % {"old": self.instance.status, "new": value}
            )
        return value


class TransferOwnershipSerializer(serializers.Serializer):
    """POST /projects/<id>/transfer-ownership: the new owner must be a member."""

    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    def validate_user(self, user: Any) -> Any:
        project: Project = self.context["object"]
        if user.pk == project.owner_id:
            raise serializers.ValidationError(_("This user is already the owner."))
        if not Membership.objects.filter(team__project=project, user=user).exists():
            raise serializers.ValidationError(_("The new owner must be a project member."))
        return user


# ----------------------------------------------
# Milestone
#
class MilestoneListSerializer(serializers.ModelSerializer):
    class Meta:
        model = Milestone
        fields = ("id", "project", "title", "due_date", "is_completed", "created_at")
        read_only_fields = fields


class MilestoneQuerySerializer(serializers.Serializer):
    """Filters of GET /milestones: ?project=1&is_completed=false."""

    project = serializers.IntegerField(required=False, min_value=1)
    is_completed = serializers.BooleanField(required=False, allow_null=True, default=None)


class MilestoneCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Milestone
        fields = ("project", "title", "due_date", "is_completed")


class MilestoneUpdateSerializer(serializers.ModelSerializer):
    """The project of a milestone cannot be changed."""

    class Meta:
        model = Milestone
        fields = ("title", "due_date", "is_completed")


# ----------------------------------------------
# ProjectLink
#
class ProjectLinkListSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectLink
        fields = ("id", "project", "title", "url", "created_at")
        read_only_fields = fields


class ProjectLinkQuerySerializer(serializers.Serializer):
    """Filters of GET /project-links: ?project=1."""

    project = serializers.IntegerField(required=False, min_value=1)


class ProjectLinkCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectLink
        fields = ("project", "title", "url")


class ProjectLinkUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectLink
        fields = ("title", "url")

    def validate_url(self, value: str) -> str:
        """The same URL twice in one project: 400, not an IntegrityError (500)."""
        same_url = ProjectLink.objects.filter(project=self.instance.project, url=value)
        if same_url.exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError(_("This project already has this link."))
        return value

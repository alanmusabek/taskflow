from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Milestone, Project, ProjectLink
from apps.teams.models import Membership

class ProjectSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(source="owner.email", read_only=True)

    class Meta:
        model = Project
        fields = (
            "id", "name", "description", "status", "deadline",
            "owner", "owner_email", "created_at", "updated_at"
        )
        read_only_fields = ("owner", "status", "created_at", "updated_at")

    def validate_deadline(self, value):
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

class MilestoneSerializer(serializers.ModelSerializer):
    class Meta:
        model = Milestone
        fields = ("id", "project", "title", "due_date", "is_completed", "created_at")
        read_only_fields = ("created_at",)

class ProjectLinkSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectLink
        fields = ("id", "project", "title", "url", "created_at")
        read_only_fields = ("created_at",)

ALLOWED_TRANSITIONS ={ 
    Project.Status.PLANNING: (Project.Status.ACTIVE, Project.Status.CANCELLED),
    Project.Status.ACTIVE: (Project.Status.COMPLETED, Project.Status.CANCELLED),
    Project.Status.COMPLETED: (),
    Project.Status.CANCELLED: (Project.Status.PLANNING,),
}

class ProjectStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ("status",)

    def validate_status(self, value):
        if value not in ALLOWED_TRANSITIONS[self.instance.status]:
            raise serializers.ValidationError(
                _("Cannot change status from %(old)s to %(new)s.")
                % {"old": self.instance.status, "new": value}
            )
        return value

class TransferOwnershipSerializer(serializers.Serializer):
    user = serializers.PrimaryKeyRelatedField(queryset=get_user_model().objects.all())

    def validate_user(self, user):
        project = self.context["project"]
        if user.pk == project.owner_id:
            raise serializers.ValidationError(_("This user is already the owner."))
        if not Membership.objects.filter(team__project=project, user=user).exists():
            raise serializers.ValidationError(_("The new owner must be a project member."))
        return user
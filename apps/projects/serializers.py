from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Milestone, Project, ProjectLink

class ProjectSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(source="owner.email", read_only=True)

    class Meta:
        model = Project
        fields = (
            "id", "name", "description", "status", "deadline",
            "owner", "owner_email", "created_at", "updated_at"
        )
        read_only_fields = ("owner", "created_at", "updated_at")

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
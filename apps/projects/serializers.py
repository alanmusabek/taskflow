from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Project

class ProjectSerializer(serializers.ModelSerializer):
    owner_email = serializers.EmailField(source="owner.email", read_only=True)

    class Meta:
        model = Project
        fields = (
            "id", "name", "description", "status", "deadline",
            "owner", "owner_email", "created_at", "update_at"
        )
        read_only_fields = ("owner", "created_at", "update_at")

    def validate(self, value):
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
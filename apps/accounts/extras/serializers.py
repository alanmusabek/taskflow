import re

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.accounts.models import Notification, Profile

PHONE_PATTERN = re.compile(r"^\+?[0-9 ()-]{7,20}$")


class ProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = Profile
        fields = ("id", "user", "email", "bio", "phone", "position", "updated_at")
        read_only_fields = ("user", "updated_at")

    def validate_phone(self, value: str) -> str:
        if value and not PHONE_PATTERN.match(value):
            raise serializers.ValidationError(_("Enter a valid phone number."))
        return value

    def validate(self, attrs: dict) -> dict:
        user = self.context["request"].user
        if self.instance is None and Profile.objects.filter(user=user).exists():
            raise serializers.ValidationError(_("You already have a profile."))
        return attrs


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "user", "title", "message", "is_read", "created_at")
        read_only_fields = ("created_at",)


class NotificationReadSerializer(serializers.ModelSerializer):
    """The owner may only mark a notification as read or unread."""

    class Meta:
        model = Notification
        fields = ("is_read",)

    def to_representation(self, instance: Notification) -> dict:
        return NotificationSerializer(instance).data

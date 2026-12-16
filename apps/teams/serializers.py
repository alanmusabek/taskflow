from datetime import datetime
from typing import Any

from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from apps.accounts.serializers import UserShortSerializer
from apps.projects.models import Project

from .models import Membership, Team, TeamMeeting

User = get_user_model()


class ProjectShortSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ("id", "name")
        read_only_fields = fields


class MembershipListSerializer(serializers.ModelSerializer):
    user = UserShortSerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ("id", "user", "role", "joined_at")
        read_only_fields = fields


class MembershipCreateSerializer(serializers.ModelSerializer):
    user = serializers.PrimaryKeyRelatedField(queryset=User.objects.filter(is_active=True))

    class Meta:
        model = Membership
        fields = ("user", "role")

    def validate_user(self, user: Any) -> Any:
        team: Team = self.context["team"]
        if Membership.objects.filter(team=team, user=user).exists():
            raise serializers.ValidationError(_("This user is already in the team."))
        return user


class MembershipUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = ("role",)


class TeamListSerializer(serializers.ModelSerializer):
    project = ProjectShortSerializer(read_only=True)
    members_count = serializers.IntegerField(read_only=True)
    meetings_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Team
        fields = ("id", "name", "project", "members_count", "meetings_count", "created_at")
        read_only_fields = fields


class TeamDetailSerializer(TeamListSerializer):
    members = serializers.SerializerMethodField()

    class Meta(TeamListSerializer.Meta):
        fields = (
            "id", "name", "description", "project", "members",
            "members_count", "meetings_count", "created_at",
        )
        read_only_fields = fields

    def get_members(self, obj: Team) -> list[dict[str, Any]]:
        memberships = obj.memberships.select_related("user")
        return MembershipListSerializer(memberships, many=True).data


class TeamQuerySerializer(serializers.Serializer):
    project = serializers.IntegerField(required=False, min_value=1)
    search = serializers.CharField(required=False, max_length=100)


class TeamCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ("name", "description", "project")


class TeamUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ("name", "description")

    def validate_name(self, value: str) -> str:
        same_name = Team.objects.filter(project=self.instance.project, name=value)
        if same_name.exclude(pk=self.instance.pk).exists():
            raise serializers.ValidationError(_("The project already has a team with this name."))
        return value


class TeamMeetingListSerializer(serializers.ModelSerializer):
    created_by = UserShortSerializer(read_only=True)

    class Meta:
        model = TeamMeeting
        fields = ("id", "team", "title", "scheduled_at", "created_by")
        read_only_fields = fields


class TeamMeetingDetailSerializer(serializers.ModelSerializer):
    created_by = UserShortSerializer(read_only=True)
    team = serializers.SerializerMethodField()

    class Meta:
        model = TeamMeeting
        fields = ("id", "team", "title", "agenda", "scheduled_at", "created_by", "created_at")
        read_only_fields = fields

    def get_team(self, obj: TeamMeeting) -> dict[str, Any]:
        return {"id": obj.team_id, "name": obj.team.name, "project": obj.team.project_id}


class TeamMeetingQuerySerializer(serializers.Serializer):
    team = serializers.IntegerField(required=False, min_value=1)
    upcoming = serializers.BooleanField(required=False, allow_null=True, default=None)


class FutureTimeMixin:
    def validate_scheduled_at(self, value: datetime) -> datetime:
        if value <= timezone.now():
            raise serializers.ValidationError(_("The meeting time must be in the future."))
        return value


class TeamMeetingCreateSerializer(FutureTimeMixin, serializers.ModelSerializer):
    class Meta:
        model = TeamMeeting
        fields = ("team", "title", "agenda", "scheduled_at")


class TeamMeetingUpdateSerializer(FutureTimeMixin, serializers.ModelSerializer):
    class Meta:
        model = TeamMeeting
        fields = ("title", "agenda", "scheduled_at")

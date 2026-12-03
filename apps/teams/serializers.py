from rest_framework import serializers

from apps.teams.models import Team, TeamMeeting, Membership

class TeamSerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = "__all__"
        read_only_fields = ("id", "created_at")

class MembershipSerializer(serializers.ModelSerializer):
    class Meta:
        model = Membership
        fields = "__all__"
        read_only_fields = ("id", "joined_at")

class TeamMeetingSerializer(serializers.ModelSerializer):
    class Meta:
        model = TeamMeeting
        fields = "__all__"
        read_only_fields = ("id", "created_at", "created_by")

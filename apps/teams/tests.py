from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import resolve
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.projects.models import Project

from .models import Membership, Team, TeamMeeting
from .tasks import send_daily_meetings_digest, send_meeting_reminder

User = get_user_model()

API = "/api/teams/v1"


class MembershipTests(TestCase):
    def setUp(self) -> None:
        self.user = User.objects.create_user(email="test@example.com", password="12345678")
        self.project = Project.objects.create(name="Test project", owner=self.user)
        self.team = Team.objects.create(name="Team A", project=self.project)

    def test_duplicate_membership_is_forbidden(self) -> None:
        Membership.objects.create(team=self.team, user=self.user)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.objects.create(team=self.team, user=self.user)

    def test_duplicate_team_name_in_project_is_forbidden(self) -> None:
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Team.objects.create(name="Team A", project=self.project)

    def test_related_names(self) -> None:
        Membership.objects.create(team=self.team, user=self.user)
        self.assertEqual(list(self.project.teams.all()), [self.team])
        self.assertEqual(self.team.memberships.count(), 1)
        self.assertEqual(self.user.memberships.count(), 1)


class TeamApiTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.stranger = User.objects.create_user(email="stranger@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        self.team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=self.team, user=self.member)

    def test_meetings_url_is_not_taken_by_team_detail(self) -> None:
        self.assertEqual(resolve(f"{API}/meetings").url_name, "meeting-list")

    def test_owner_creates_team_and_becomes_lead(self) -> None:
        self.client.force_authenticate(self.owner)
        response = self.client.post(f"{API}/teams", {"name": "Frontend", "project": self.project.pk})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["members_count"], 1)
        self.assertEqual(response.json()["members"][0]["role"], "lead")

    def test_member_cannot_create_team(self) -> None:
        self.client.force_authenticate(self.member)
        response = self.client.post(f"{API}/teams", {"name": "QA", "project": self.project.pk})
        self.assertEqual(response.status_code, 403)

    def test_duplicate_team_name_is_400(self) -> None:
        self.client.force_authenticate(self.owner)
        response = self.client.post(f"{API}/teams", {"name": "Backend", "project": self.project.pk})
        self.assertEqual(response.status_code, 400)

    def test_detail_has_nested_members(self) -> None:
        self.client.force_authenticate(self.member)
        data = self.client.get(f"{API}/teams/{self.team.pk}").json()
        self.assertEqual(data["members"][0]["user"]["email"], "member@example.com")
        self.assertEqual(data["project"]["name"], "TaskFlow")

    def test_stranger_gets_404(self) -> None:
        self.client.force_authenticate(self.stranger)
        self.assertEqual(self.client.get(f"{API}/teams/{self.team.pk}").status_code, 404)
        self.assertEqual(self.client.get(f"{API}/teams").json()["count"], 0)

    def test_member_can_read_but_not_change(self) -> None:
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(f"{API}/teams/{self.team.pk}/members").status_code, 200)
        response = self.client.patch(f"{API}/teams/{self.team.pk}", {"name": "New"})
        self.assertEqual(response.status_code, 403)

    def test_owner_adds_changes_and_removes_member(self) -> None:
        self.client.force_authenticate(self.owner)
        url = f"{API}/teams/{self.team.pk}/members"
        response = self.client.post(url, {"user": self.stranger.pk})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.post(url, {"user": self.stranger.pk}).status_code, 400)
        member_id = response.json()["id"]
        response = self.client.patch(f"{url}/{member_id}", {"role": "lead"})
        self.assertEqual(response.json()["role"], "lead")
        self.assertEqual(self.client.delete(f"{url}/{member_id}").status_code, 204)
        self.assertEqual(self.client.delete(f"{url}/{member_id}").status_code, 404)


class MeetingApiTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        self.team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=self.team, user=self.member)

    def meeting_data(self, hours: int = 3) -> dict:
        when = timezone.now() + timedelta(hours=hours)
        return {"team": self.team.pk, "title": "Planning", "scheduled_at": when.isoformat()}

    def test_owner_creates_meeting_and_reminder_is_sent(self) -> None:
        self.client.force_authenticate(self.owner)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f"{API}/meetings", self.meeting_data())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 2)

    def test_member_cannot_create_meeting(self) -> None:
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.post(f"{API}/meetings", self.meeting_data()).status_code, 403)

    def test_meeting_in_the_past_is_400(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post(f"{API}/meetings", self.meeting_data(-1)).status_code, 400)

    def test_old_reminder_does_nothing_after_the_time_changed(self) -> None:
        meeting = TeamMeeting.objects.create(
            team=self.team, title="Sync", created_by=self.owner,
            scheduled_at=timezone.now() + timedelta(hours=2),
        )
        old_time = meeting.scheduled_at.isoformat()
        meeting.scheduled_at += timedelta(hours=1)
        meeting.save()
        self.assertEqual(send_meeting_reminder(meeting.pk, old_time), 0)
        self.assertEqual(send_meeting_reminder(meeting.pk, meeting.scheduled_at.isoformat()), 2)

    def test_daily_digest(self) -> None:
        TeamMeeting.objects.create(
            team=self.team, title="Sync", created_by=self.owner,
            scheduled_at=timezone.now() + timedelta(hours=2),
        )
        self.assertEqual(send_daily_meetings_digest(), 2)

    def test_filter_upcoming(self) -> None:
        TeamMeeting.objects.create(
            team=self.team, title="Old", created_by=self.owner,
            scheduled_at=timezone.now() - timedelta(days=1),
        )
        TeamMeeting.objects.create(
            team=self.team, title="New", created_by=self.owner,
            scheduled_at=timezone.now() + timedelta(days=1),
        )
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(f"{API}/meetings").json()["count"], 2)
        self.assertEqual(self.client.get(f"{API}/meetings?upcoming=true").json()["count"], 1)

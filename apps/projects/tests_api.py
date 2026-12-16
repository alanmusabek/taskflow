from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.tasks.models import Task, TaskStatus
from apps.teams.models import Membership, Team

from .models import Milestone, Project, ProjectLink
from .services import get_project_stats
from .tasks import email_project_report, notify_status_changed, send_deadline_reminders

User = get_user_model()

API = "/api/projects/v1"


class MilestoneAndLinkTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=team, user=self.member)

    def test_owner_can_create_milestone(self) -> None:
        self.client.force_authenticate(self.owner)
        response = self.client.post(f"{API}/milestones", {"project": self.project.pk, "title": "MVP"})
        self.assertEqual(response.status_code, 201)

    def test_member_can_read_but_not_create(self) -> None:
        Milestone.objects.create(project=self.project, title="MVP")
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(f"{API}/milestones").json()["count"], 1)
        response = self.client.post(f"{API}/milestones", {"project": self.project.pk, "title": "New"})
        self.assertEqual(response.status_code, 403)

    def test_filter_milestones_by_is_completed(self) -> None:
        Milestone.objects.create(project=self.project, title="MVP", is_completed=True)
        Milestone.objects.create(project=self.project, title="Beta")
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(f"{API}/milestones").json()["count"], 2)
        response = self.client.get(f"{API}/milestones?is_completed=false")
        self.assertEqual(response.json()["count"], 1)

    def test_member_cannot_delete_link(self) -> None:
        link = ProjectLink.objects.create(project=self.project, title="GitHub", url="https://github.com/x")
        self.client.force_authenticate(self.member)
        response = self.client.delete(f"{API}/project-links/{link.pk}")
        self.assertEqual(response.status_code, 403)

    def test_owner_can_create_link_without_duplicates(self) -> None:
        self.client.force_authenticate(self.owner)
        data = {"project": self.project.pk, "title": "GitHub", "url": "https://github.com/x"}
        self.assertEqual(self.client.post(f"{API}/project-links", data).status_code, 201)
        self.assertEqual(self.client.post(f"{API}/project-links", data).status_code, 400)


class BusinessEndpointTests(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=team, user=self.member)
        self.client.force_authenticate(self.owner)
        self.url = f"{API}/projects/{self.project.pk}"

    def test_stats_are_cached_and_reset(self) -> None:
        Task.objects.create(title="Done", project=self.project, created_by=self.owner, status=TaskStatus.DONE)
        self.assertEqual(self.client.get(self.url + "/stats").json()["tasks_total"], 1)
        Task.objects.create(title="Open", project=self.project, created_by=self.owner)
        stats = self.client.get(self.url + "/stats").json()
        self.assertEqual(stats["tasks_total"], 2)
        self.assertEqual(stats["progress"], 50)

    def test_stats_from_cache_are_not_empty(self) -> None:
        """The old bug: the second call (from Redis) returned None."""
        first = get_project_stats(self.project)
        second = get_project_stats(self.project)
        self.assertIsNotNone(second)
        self.assertEqual(first, second)

    def test_allowed_status_change(self) -> None:
        response = self.client.post(self.url + "/change-status", {"status": "Active"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "Active")

    def test_not_allowed_status_change(self) -> None:
        response = self.client.post(self.url + "/change-status", {"status": "Completed"})
        self.assertEqual(response.status_code, 400)

    def test_members_list(self) -> None:
        response = self.client.get(self.url + "/members")
        self.assertEqual(len(response.json()), 2)

    def test_transfer_ownership_to_member(self) -> None:
        response = self.client.post(self.url + "/transfer-ownership", {"user": self.member.pk})
        self.assertEqual(response.status_code, 200)
        self.project.refresh_from_db()
        self.assertEqual(self.project.owner, self.member)

    def test_cannot_transfer_to_stranger(self) -> None:
        stranger = User.objects.create_user(email="stranger@example.com", password="Pass12345!")
        response = self.client.post(self.url + "/transfer-ownership", {"user": stranger.pk})
        self.assertEqual(response.status_code, 400)

    def test_email_report_endpoint(self) -> None:
        response = self.client.post(self.url + "/email-report")
        self.assertEqual(response.status_code, 202)

    def test_report(self) -> None:
        response = self.client.get(self.url + "/report")
        self.assertEqual(response.status_code, 200)
        self.assertIn("stats", response.json())


class CeleryTaskTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=team, user=self.member)

    def test_deadline_reminder(self) -> None:
        self.project.deadline = timezone.localdate() + timedelta(days=2)
        self.project.save()
        self.assertEqual(send_deadline_reminders(), 1)
        self.assertEqual(mail.outbox[0].to, [self.owner.email])

    def test_status_change_email(self) -> None:
        self.assertEqual(notify_status_changed(self.project.pk), 2)
        self.assertEqual(len(mail.outbox), 2)

    def test_report_csv(self) -> None:
        Task.objects.create(title="Login page", project=self.project, created_by=self.owner)
        email_project_report(self.project.pk, self.owner.email)
        name, content, mimetype = mail.outbox[0].attachments[0]
        self.assertEqual(mimetype, "text/csv")
        self.assertIn("Login page", content)


class ProjectPermissionTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.stranger = User.objects.create_user(email="stranger@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=team, user=self.member)
        self.url = f"{API}/projects/{self.project.pk}"

    def test_owner_can_update_and_delete(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(self.url, {"name": "New"}).status_code, 200)
        self.assertEqual(self.client.delete(self.url).status_code, 204)

    def test_member_can_read_but_not_change(self) -> None:
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertEqual(self.client.patch(self.url, {"name": "New"}).status_code, 403)
        self.assertEqual(self.client.delete(self.url).status_code, 403)

    def test_stranger_cannot_see_project(self) -> None:
        self.client.force_authenticate(self.stranger)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_anonymous_user_is_rejected(self) -> None:
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_bad_ids(self) -> None:
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.get(f"{API}/projects/abc").status_code, 400)
        self.assertEqual(self.client.get(f"{API}/projects/99999999999999999999").status_code, 404)

    def test_cannot_delete_project_with_tasks(self) -> None:
        Task.objects.create(title="Task", project=self.project, created_by=self.owner)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.delete(self.url).status_code, 400)


class ProjectCrudTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.other = User.objects.create_user(email="other@example.com", password="Pass12345!")
        self.client.force_authenticate(self.owner)

    def test_create_project_sets_owner(self) -> None:
        response = self.client.post(f"{API}/projects", {"name": "New"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["owner"]["id"], self.owner.pk)
        self.assertEqual(response.json()["tasks_count"], 0)

    def test_cannot_create_with_past_deadline(self) -> None:
        past = timezone.localdate() - timedelta(days=1)
        response = self.client.post(f"{API}/projects", {"name": "Old", "deadline": past})
        self.assertEqual(response.status_code, 400)

    def test_list_shows_only_my_projects(self) -> None:
        Project.objects.create(name="Mine", owner=self.owner)
        Project.objects.create(name="Not mine", owner=self.other)
        self.assertEqual(self.client.get(f"{API}/projects").json()["count"], 1)

    def test_search_by_name(self) -> None:
        Project.objects.create(name="Alpha", owner=self.owner)
        Project.objects.create(name="Beta", owner=self.owner)
        self.assertEqual(self.client.get(f"{API}/projects?search=Alp").json()["count"], 1)

    def test_wrong_filter_is_400(self) -> None:
        self.assertEqual(self.client.get(f"{API}/projects?status=Unknown").status_code, 400)

    def test_list_counts_without_n_plus_1(self) -> None:
        """The numbers come from annotate(): the same queries for 1 and for 5 projects."""
        for index in range(5):
            project = Project.objects.create(name=f"P{index}", owner=self.owner)
            Task.objects.create(title="Task", project=project, created_by=self.owner)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(f"{API}/projects")
        self.assertEqual(response.json()["results"][0]["tasks_count"], 1)
        self.assertLessEqual(len(queries), 4)

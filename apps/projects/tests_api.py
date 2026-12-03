from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase
from django.core.cache import cache
from django.core import mail
from django.utils import timezone
from datetime import timedelta

from apps.teams.models import Membership, Team
from apps.tasks.models import Task, TaskStatus

from .tasks import email_project_report, notify_status_changed, send_deadline_reminders
from .models import Milestone, Project, ProjectLink

User = get_user_model()


class MilestoneAndLinkTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
        self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
        team = Team.objects.create(name="Backend", project=self.project)
        Membership.objects.create(team=team, user=self.member)

    def test_owner_can_create_milestone(self) -> None:
        self.client.force_authenticate(self.owner)
        response = self.client.post("/api/milestones/", {"project": self.project.pk, "title": "MVP"})
        self.assertEqual(response.status_code, 201)

    def test_member_can_read_but_not_create(self) -> None:
        Milestone.objects.create(project=self.project, title="MVP")
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get("/api/milestones/").json()["count"], 1)
        response = self.client.post("/api/milestones/", {"project": self.project.pk, "title": "New"})
        self.assertEqual(response.status_code, 403)

    def test_member_cannot_delete_link(self) -> None:
        link = ProjectLink.objects.create(project=self.project, title="GitHub", url="https://github.com/x")
        self.client.force_authenticate(self.member)
        response = self.client.delete(f"/api/project-links/{link.pk}/")
        self.assertEqual(response.status_code, 403)

    def test_owner_can_create_link_without_duplicates(self) -> None:
        self.client.force_authenticate(self.owner)
        data = {"project": self.project.pk, "title": "GitHub", "url": "https://github.com/x"}
        self.assertEqual(self.client.post("/api/project-links/", data).status_code, 201)
        self.assertEqual(self.client.post("/api/project-links/", data).status_code, 400)

class BusinessEndpointTests(APITestCase):
    def setUp(self) -> None:
            cache.clear()
            self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
            self.member = User.objects.create_user(email="member@example.com", password="Pass12345!")
            self.project = Project.objects.create(name="TaskFlow", owner=self.owner)
            team = Team.objects.create(name="Backend", project=self.project)
            Membership.objects.create(team=team, user=self.member)
            self.client.force_authenticate(self.owner)
            self.url = f"/api/projects/{self.project.pk}/"

    def test_stats_are_cached_and_reset(self) -> None:
            Task.objects.create(title="Done", project=self.project, created_by=self.owner, status=TaskStatus.DONE)
            self.assertEqual(self.client.get(self.url + "stats/").json()["tasks_total"], 1)
            Task.objects.create(title="Open", project=self.project, created_by=self.owner)
            stats = self.client.get(self.url + "stats/").json()
            self.assertEqual(stats["tasks_total"], 2)
            self.assertEqual(stats["progress"], 50)
    
    def test_allowed_status_change(self) -> None:
        response = self.client.post(self.url + "change-status/", {"status": "Active"})
        self.assertEqual(response.status_code, 200)
    
    def test_not_allowed_status_change(self) -> None:
        response = self.client.post(self.url + "change-status/", {"status": "Completed"})
        self.assertEqual(response.status_code, 400)
    
    def test_members_list(self) -> None:
        response = self.client.get(self.url + "members/")
        self.assertEqual(len(response.json()), 2)
    
    def test_transfer_ownership_to_member(self) -> None:
        response = self.client.post(self.url + "transfer-ownership/", {"user": self.member.pk})
        self.assertEqual(response.status_code, 200)
        self.project.refresh_from_db()
        self.assertEqual(self.project.owner, self.member)
    
    def test_cannot_transfer_to_stranger(self) -> None:
        stranger = User.objects.create_user(email="stranger@example.com", password="Pass12345!")
        response = self.client.post(self.url + "transfer-ownership/", {"user": stranger.pk})
        self.assertEqual(response.status_code, 400)

    def test_email_report_endpoint(self) -> None:
        responce = self.client.post(self.url + "email-report/")
        self.assertEqual(responce.status_code, 202) 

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
        self.url = f"/api/projects/{self.project.pk}/"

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
        self.assertIn(self.client.get(self.url).status_code, (401, 403))

class ProjectCrudTests(APITestCase):
    def setUp(self) -> None:
        self.owner = User.objects.create_user(email="owner@example.com", password="Pass12345!")
        self.other = User.objects.create_user(email="other@example.com", password="Pass12345!")
        self.client.force_authenticate(self.owner)

    def test_create_project_sets_owner(self) -> None:
        response = self.client.post("/api/projects/", {"name": "New"})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["owner"], self.owner.pk)

    def test_cannot_create_with_past_deadline(self) -> None:
        past = timezone.localdate() - timedelta(days=1)
        response = self.client.post("/api/projects/", {"name": "Old", "deadline": past})
        self.assertEqual(response.status_code, 400)

    def test_list_shows_only_my_projects(self) -> None:
        Project.objects.create(name="Mine", owner=self.owner)
        Project.objects.create(name="Not mine", owner=self.other)
        self.assertEqual(self.client.get("/api/projects/").json()["count"], 1)

    def test_search_by_name(self) -> None:
        Project.objects.create(name="Alpha", owner=self.owner)
        Project.objects.create(name="Beta", owner=self.owner)
        self.assertEqual(self.client.get("/api/projects/?search=Alp").json()["count"], 1)
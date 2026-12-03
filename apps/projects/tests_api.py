from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from apps.teams.models import Membership, Team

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
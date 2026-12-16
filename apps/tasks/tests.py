from datetime import timedelta
from typing import Any
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.tasks.caches import TaskStatsCacheAccessor
from apps.tasks.forms import TaskAdminForm
from apps.tasks.models import Label, TimeEntry
from apps.tasks.tasks import send_overdue_tasks_digest
from apps.teams.models import Membership, Team

from .models import Task, TaskStatus

User = get_user_model()


def make_user(email: str, **extra: Any) -> "User":
    return User.objects.create_user(
        email=email, password="pass12345", first_name="F", last_name="L", **extra
    )


class BaseCase(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.owner = make_user("owner@x.com")
        cls.member = make_user("member@x.com")
        cls.outsider = make_user("outsider@x.com")
        cls.project = Project.objects.create(name="P", owner=cls.owner)
        cls.team = Team.objects.create(name="T", project=cls.project)
        cls.membership = Membership.objects.create(team=cls.team, user=cls.member)
        cls.task = Task.objects.create(
            title="Task", project=cls.project, created_by=cls.owner, assignee=cls.member
        )


class TaskModelTests(BaseCase):
    def test_assignee_must_be_participant(self) -> None:
        with self.assertRaises(ValidationError):
            Task.objects.create(
                title="x", project=self.project, created_by=self.owner,
                assignee=self.outsider,
            )

    def test_creator_must_be_participant(self) -> None:
        with self.assertRaises(ValidationError):
            Task.objects.create(title="x", project=self.project, created_by=self.outsider)

    def test_due_date_in_past_rejected_on_create(self) -> None:
        with self.assertRaises(ValidationError):
            Task.objects.create(
                title="x", project=self.project, created_by=self.owner,
                due_date=timezone.localdate() - timedelta(days=1),
            )

    def test_overdue_task_can_still_be_completed(self) -> None:
        task = Task.objects.create(
            title="x", project=self.project, created_by=self.owner,
            due_date=timezone.localdate(),
        )
        Task.objects.filter(pk=task.pk).update(
            due_date=timezone.localdate() - timedelta(days=3)
        )
        task = Task.objects.get(pk=task.pk)
        task.status = TaskStatus.DONE
        task.save()
        self.assertEqual(Task.objects.get(pk=task.pk).status, TaskStatus.DONE)

    def test_task_with_removed_assignee_stays_editable(self) -> None:
        self.membership.delete()
        task = Task.objects.get(pk=self.task.pk)
        task.status = TaskStatus.IN_PROGRESS
        task.save()

    def test_new_assignee_still_validated_on_update(self) -> None:
        task = Task.objects.get(pk=self.task.pk)
        task.assignee = self.outsider
        with self.assertRaises(ValidationError):
            task.save()


class TaskViewTests(BaseCase):
    def test_login_required(self) -> None:
        r = self.client.get(reverse("tasks:detail", args=[self.task.pk]))
        self.assertEqual(r.status_code, 302)

    def test_outsider_forbidden(self) -> None:
        self.client.force_login(self.outsider)
        for name, args in [
            ("tasks:list", [self.project.pk]),
            ("tasks:create", [self.project.pk]),
            ("tasks:detail", [self.task.pk]),
            ("tasks:update", [self.task.pk]),
            ("tasks:delete", [self.task.pk]),
        ]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 403, name)

    def test_pages_render(self) -> None:
        self.client.force_login(self.owner)
        for name, args in [
            ("tasks:mine", []),
            ("tasks:list", [self.project.pk]),
            ("tasks:create", [self.project.pk]),
            ("tasks:detail", [self.task.pk]),
            ("tasks:update", [self.task.pk]),
            ("tasks:delete", [self.task.pk]),
        ]:
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200, name)

    def test_create_task(self) -> None:
        self.client.force_login(self.member)
        r = self.client.post(
            reverse("tasks:create", args=[self.project.pk]),
            {"title": "New", "status": "to_do", "priority": "low"},
        )
        task = Task.objects.get(title="New")
        self.assertRedirects(r, reverse("tasks:detail", args=[task.pk]))
        self.assertEqual(task.created_by, self.member)

    def test_create_with_past_due_date_shows_form_error(self) -> None:
        self.client.force_login(self.owner)
        r = self.client.post(
            reverse("tasks:create", args=[self.project.pk]),
            {"title": "New", "status": "to_do", "priority": "low",
             "due_date": (timezone.localdate() - timedelta(days=1)).isoformat()},
        )
        self.assertEqual(r.status_code, 200)
        self.assertFormError(r.context["form"], "due_date", "Due date cannot be earlier than creation date.")

    def test_superuser_can_create_in_any_project(self) -> None:
        admin = make_user("admin@x.com", is_superuser=True, is_staff=True)
        self.client.force_login(admin)
        r = self.client.post(
            reverse("tasks:create", args=[self.project.pk]),
            {"title": "By admin", "status": "to_do", "priority": "low"},
        )
        self.assertEqual(r.status_code, 302)

    def test_member_who_is_not_creator_or_assignee_cannot_edit(self) -> None:
        other = make_user("other@x.com")
        Membership.objects.create(team=self.team, user=other)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("tasks:update", args=[self.task.pk])).status_code, 403)

    def test_delete(self) -> None:
        self.client.force_login(self.owner)
        self.client.post(reverse("tasks:delete", args=[self.task.pk]))
        self.assertFalse(Task.objects.filter(pk=self.task.pk).exists())

    def test_filters(self) -> None:
        self.client.force_login(self.owner)
        r = self.client.get(reverse("tasks:list", args=[self.project.pk]), {"status": "done"})
        self.assertEqual(len(r.context["tasks"]), 0)
        r = self.client.get(reverse("tasks:list", args=[self.project.pk]), {"q": "task"})
        self.assertEqual(len(r.context["tasks"]), 1)

    def test_my_tasks(self) -> None:
        self.client.force_login(self.member)
        r = self.client.get(reverse("tasks:mine"))
        self.assertEqual(list(r.context["tasks"]), [self.task])


class TaskAdminTests(BaseCase):
    def setUp(self) -> None:
        admin = make_user("admin@x.com", is_superuser=True, is_staff=True)
        self.client.force_login(admin)

    def test_changelist_and_change_page(self) -> None:
        self.assertEqual(self.client.get(reverse("admin:tasks_task_changelist")).status_code, 200)
        self.assertEqual(self.client.get(reverse("admin:tasks_task_change", args=[self.task.pk])).status_code, 200)

    def test_admin_form_checks(self) -> None:
        from .forms import TaskAdminForm

        form = TaskAdminForm({"title": "ab", "project": self.project.pk, "created_by": self.owner.pk,
                              "status": "done", "priority": "low"})
        self.assertFalse(form.is_valid())
        self.assertIn("title", form.errors)
        self.assertIn("assignee", form.errors)


# ----------------------------------------------
# REST API, signals, emails
#

TASKS_URL = "/api/tasks/v1/tasks"
LABELS_URL = "/api/tasks/v1/labels"
TIME_ENTRIES_URL = "/api/tasks/v1/time-entries"
EMAIL_TASK = "apps.tasks.signals.send_task_assigned_email.delay"


class TaskApiTests(BaseCase):
    def setUp(self) -> None:
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def test_create_sends_email_and_clears_stats(self) -> None:
        TaskStatsCacheAccessor.set(self.owner.id, {"old": True})
        with patch(EMAIL_TASK) as delay, self.captureOnCommitCallbacks(execute=True):
            r = self.api.post(
                TASKS_URL,
                {"title": "Api", "project": self.project.pk, "assignee": self.member.pk},
                format="json",
            )
        self.assertEqual(r.status_code, 201, r.data)
        delay.assert_called_once_with(task_id=r.data["id"])
        self.assertIsNone(TaskStatsCacheAccessor.get(self.owner.id))

    def test_update_emails_only_a_new_assignee(self) -> None:
        url = f"{TASKS_URL}/{self.task.pk}"
        with patch(EMAIL_TASK) as delay, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.api.patch(url, {"title": "New title"}, format="json").status_code, 200)
            self.assertFalse(delay.called)
            self.assertEqual(self.api.patch(url, {"assignee": self.owner.pk}, format="json").status_code, 200)
        delay.assert_called_once_with(task_id=self.task.pk)

    def test_delete_clears_stats(self) -> None:
        TaskStatsCacheAccessor.set(self.member.id, {"old": True})
        r = self.api.delete(f"{TASKS_URL}/{self.task.pk}")
        self.assertEqual(r.status_code, 204)
        self.assertIsNone(TaskStatsCacheAccessor.get(self.member.id))

    def test_stats(self) -> None:
        r = self.api.get(f"{TASKS_URL}/stats")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["by_status"]["to_do"], 1)

    def test_detail_has_nested_objects(self) -> None:
        r = self.api.get(f"{TASKS_URL}/{self.task.pk}")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["project"]["name"], self.project.name)
        self.assertEqual(r.data["created_by"]["email"], self.task.created_by.email)
        self.assertEqual(r.data["labels"], [])

    def test_create_publishes_event(self) -> None:
        with patch("apps.tasks.signals.publish_task_event") as publish, \
                self.captureOnCommitCallbacks(execute=True):
            r = self.api.post(TASKS_URL, {"title": "Event", "project": self.project.pk}, format="json")
        self.assertEqual(r.status_code, 201)
        publish.assert_called_once()
        self.assertEqual(publish.call_args.args[0], "task.created")

    def test_only_owner_creates_labels(self) -> None:
        data = {"name": "bug", "project": self.project.pk}
        self.assertEqual(self.api.post(LABELS_URL, data, format="json").status_code, 201)

        member_api = APIClient()
        member_api.force_authenticate(self.member)
        r = member_api.post(LABELS_URL, {**data, "name": "feature"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("project", r.data)

    def test_list_has_nested_objects_and_comments_count(self) -> None:
        label = Label.objects.create(name="bug", project=self.project)
        self.task.labels.add(label)
        r = self.api.get(TASKS_URL)
        self.assertEqual(r.status_code, 200)
        task = r.data["results"][0]
        self.assertEqual(task["assignee"]["email"], self.member.email)
        self.assertEqual(task["labels"][0]["name"], "bug")
        self.assertEqual(task["comments_count"], 0)

    def test_list_has_no_n_plus_one(self) -> None:
        for i in range(5):
            task = Task.objects.create(
                title=f"Task {i}", project=self.project, created_by=self.owner, assignee=self.member
            )
            task.labels.add(Label.objects.create(name=f"label {i}", project=self.project))
        with self.assertNumQueries(3):
            self.api.get(f"{TASKS_URL}?page_size=2")
        with self.assertNumQueries(3):
            self.api.get(f"{TASKS_URL}?page_size=6")

    def test_wrong_filters_give_400(self) -> None:
        too_big = "99999999999999999999"
        self.assertEqual(self.api.get(f"{TASKS_URL}?project={too_big}").status_code, 400)
        self.assertEqual(self.api.get(f"{TASKS_URL}?status=wrong").status_code, 400)
        self.assertEqual(self.api.get(f"{LABELS_URL}?project={too_big}").status_code, 400)
        self.assertEqual(self.api.get(f"{TIME_ENTRIES_URL}?task={too_big}").status_code, 400)

    def test_filter_by_project_and_status(self) -> None:
        r = self.api.get(f"{TASKS_URL}?project={self.project.pk}&status=to_do")
        self.assertEqual(r.data["count"], 1)
        r = self.api.get(f"{TASKS_URL}?project=12345")
        self.assertEqual(r.data["count"], 0)

    def test_change_status_without_status_gives_400(self) -> None:
        r = self.api.patch(f"{TASKS_URL}/{self.task.pk}/status", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("status", r.data)

    def test_without_token_is_401(self) -> None:
        anonymous_api = APIClient()
        self.assertEqual(anonymous_api.get(TASKS_URL).status_code, 401)
        self.assertEqual(anonymous_api.get(LABELS_URL).status_code, 401)
        self.assertEqual(anonymous_api.get(TIME_ENTRIES_URL).status_code, 401)

    def test_not_found_message_is_translated(self) -> None:
        r = self.api.get(f"{LABELS_URL}/999999", HTTP_ACCEPT_LANGUAGE="ru")
        self.assertEqual(r.status_code, 404)
        self.assertIn("Метка", str(r.data))

    def test_task_of_another_project_is_404(self) -> None:
        outsider_api = APIClient()
        outsider_api.force_authenticate(self.outsider)
        url = f"{TASKS_URL}/{self.task.pk}"
        self.assertEqual(outsider_api.get(url).status_code, 404)
        self.assertEqual(outsider_api.patch(url, {"title": "New"}, format="json").status_code, 404)
        self.assertEqual(outsider_api.delete(url).status_code, 404)

    def test_member_can_read_but_not_delete_a_task(self) -> None:
        other_task = Task.objects.create(title="Owner's", project=self.project, created_by=self.owner)
        member_api = APIClient()
        member_api.force_authenticate(self.member)
        url = f"{TASKS_URL}/{other_task.pk}"
        self.assertEqual(member_api.get(url).status_code, 200)
        self.assertEqual(member_api.delete(url).status_code, 403)

    def test_rename_label_to_existing_name_gives_400(self) -> None:
        Label.objects.create(name="bug", project=self.project)
        label = Label.objects.create(name="ui", project=self.project)
        r = self.api.patch(f"{LABELS_URL}/{label.pk}", {"name": "bug"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("name", r.data)
        r = self.api.patch(f"{LABELS_URL}/{label.pk}", {"name": "ui", "color": "#ff0000"}, format="json")
        self.assertEqual(r.status_code, 200)

    def test_errors_are_translated(self) -> None:
        r = self.api.post(
            TASKS_URL,
            {"title": "Old", "project": self.project.pk, "due_date": "2000-01-01"},
            format="json",
            HTTP_ACCEPT_LANGUAGE="ru",
        )
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.data["due_date"], ["Срок не может быть раньше даты создания."])


class TaskSignalTests(BaseCase):
    def test_html_form_create_sends_email(self) -> None:
        self.client.force_login(self.owner)
        with patch(EMAIL_TASK) as delay, self.captureOnCommitCallbacks(execute=True):
            self.client.post(
                reverse("tasks:create", args=[self.project.pk]),
                {"title": "Html", "status": "to_do", "priority": "low", "assignee": self.member.pk},
            )
        delay.assert_called_once()


class TaskEmailTests(BaseCase):
    def test_overdue_digest_uses_plural_forms(self) -> None:
        Task.objects.create(title="Second", project=self.project, created_by=self.owner, assignee=self.member)
        Task.objects.filter(assignee=self.member).update(
            due_date=timezone.localdate() - timedelta(days=1)
        )
        send_overdue_tasks_digest()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, "You have 2 overdue tasks")
        self.assertEqual(mail.outbox[0].to, [self.member.email])


class TaskConstraintTests(BaseCase):
    def test_minutes_are_checked_by_the_database(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            TimeEntry.objects.create(task=self.task, user=self.owner, minutes=0)

    def test_admin_form_rejects_label_of_another_project(self) -> None:
        other = Project.objects.create(name="Other", owner=self.owner)
        label = Label.objects.create(name="bug", project=other)
        form = TaskAdminForm({
            "title": "abc", "project": self.project.pk, "created_by": self.owner.pk,
            "status": "to_do", "priority": "low", "labels": [label.pk],
        })
        self.assertFalse(form.is_valid())
        self.assertIn("labels", form.errors)

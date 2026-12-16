from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.accounts.models import Notification
from apps.projects.models import Project
from apps.tasks.models import Task
from apps.teams.models import Membership, Team

from .models import Comment, Mention, Reaction
from .services import (
    get_reaction_summary,
    get_task_comment_count,
    sync_mentions,
)
from .tasks import (
    notify_mentioned_users,
    notify_task_assignee,
    send_daily_comment_digest,
)

User = get_user_model()

LIST_URL = "/api/comments/v1/comments"


def detail_url(pk: int) -> str:
    return f"/api/comments/v1/comments/{pk}"


def make_user(email):
    return User.objects.create_user(
        email=email,
        password="pass12345",
        first_name="Test",
        last_name="User",
    )


class CommentFixtureMixin:
    """Project with an owner, two members and one outsider."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = make_user("owner@test.com")
        cls.author = make_user("author@test.com")
        cls.member = make_user("member@test.com")
        cls.outsider = make_user("outsider@test.com")

        cls.project = Project.objects.create(name="Project", owner=cls.owner)
        cls.team = Team.objects.create(name="Team", project=cls.project)

        Membership.objects.create(team=cls.team, user=cls.author)
        Membership.objects.create(team=cls.team, user=cls.member)

        cls.task = Task.objects.create(
            project=cls.project,
            title="Task",
            created_by=cls.owner,
            assignee=cls.member,
        )

        cls.comment = Comment.objects.create(
            task=cls.task,
            author=cls.author,
            content="Hello",
        )

    def setUp(self):
        # Redis is shared between tests: counters and rate limits live there.
        cache.clear()


class CommentModelTests(CommentFixtureMixin, TestCase):
    def test_timestamps_are_set(self):
        self.assertIsNotNone(self.comment.created_at)
        self.assertIsNotNone(self.comment.updated_at)

    def test_empty_content_is_rejected(self):
        with self.assertRaises(ValidationError):
            Comment.objects.create(
                task=self.task, author=self.author, content="   "
            )

    def test_deleting_task_deletes_comments(self):
        self.task.delete()
        self.assertFalse(Comment.objects.filter(pk=self.comment.pk).exists())

    def test_author_with_comments_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.author.delete()

    def test_deleting_comment_deletes_mentions_and_reactions(self):
        Mention.objects.create(comment=self.comment, user=self.member)
        Reaction.objects.create(comment=self.comment, user=self.member, kind="like")
        self.comment.delete()
        self.assertEqual(Mention.objects.count(), 0)
        self.assertEqual(Reaction.objects.count(), 0)


class CommentCrudApiTests(CommentFixtureMixin, APITestCase):
    def test_anonymous_gets_401_or_403(self):
        response = self.client.get(LIST_URL)
        self.assertIn(response.status_code, (401, 403))

    def test_member_can_list_comments(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(LIST_URL, {"task": self.task.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["count"], 1)

    def test_outsider_sees_empty_list(self):
        self.client.force_authenticate(self.outsider)
        response = self.client.get(LIST_URL)
        self.assertEqual(response.data["count"], 0)

    def test_outsider_gets_404_on_detail(self):
        self.client.force_authenticate(self.outsider)
        response = self.client.get(detail_url(self.comment.pk))
        self.assertEqual(response.status_code, 404)

    def test_member_can_create_comment(self):
        self.client.force_authenticate(self.member)
        with mock.patch("apps.comments.views.notify_task_assignee.delay"):
            response = self.client.post(
                LIST_URL, {"task": self.task.pk, "content": "  New  "}
            )
        self.assertEqual(response.status_code, 201)
        comment = Comment.objects.get(pk=response.data["id"])
        self.assertEqual(comment.author, self.member)
        self.assertEqual(comment.content, "New")

    def test_author_in_body_is_ignored(self):
        self.client.force_authenticate(self.member)
        with mock.patch("apps.comments.views.notify_task_assignee.delay"):
            response = self.client.post(
                LIST_URL,
                {"task": self.task.pk, "content": "x", "author": self.owner.pk},
            )
        self.assertEqual(response.data["author"]["id"], self.member.pk)

    def test_create_publishes_event(self):
        self.client.force_authenticate(self.member)
        with mock.patch("apps.comments.views.notify_task_assignee.delay"), \
                mock.patch("apps.comments.views.publish_comment_event") as publish, \
                self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(LIST_URL, {"task": self.task.pk, "content": "Hi"})
        self.assertEqual(response.status_code, 201)
        publish.assert_called_once()
        self.assertEqual(publish.call_args.args[0], "comment.created")

    def test_detail_has_nested_author_and_task(self):
        self.client.force_authenticate(self.member)
        data = self.client.get(detail_url(self.comment.pk)).data
        self.assertEqual(data["author"]["email"], "author@test.com")
        self.assertEqual(data["task"]["title"], "Task")

    def test_outsider_cannot_create_comment(self):
        self.client.force_authenticate(self.outsider)
        response = self.client.post(
            LIST_URL, {"task": self.task.pk, "content": "Hi"}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Comment.objects.count(), 1)

    def test_empty_content_gives_400(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(
            LIST_URL, {"task": self.task.pk, "content": "   "}
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("content", response.data)

    def test_missing_task_gives_400(self):
        self.client.force_authenticate(self.member)
        response = self.client.post(LIST_URL, {"content": "Hi"})
        self.assertEqual(response.status_code, 400)

    def test_author_can_edit_own_comment(self):
        self.client.force_authenticate(self.author)
        response = self.client.patch(
            detail_url(self.comment.pk), {"content": "Edited"}
        )
        self.assertEqual(response.status_code, 200)
        self.comment.refresh_from_db()
        self.assertEqual(self.comment.content, "Edited")

    def test_task_cannot_be_changed(self):
        other = Task.objects.create(
            project=self.project, title="Other", created_by=self.owner
        )
        self.client.force_authenticate(self.author)
        response = self.client.patch(
            detail_url(self.comment.pk), {"task": other.pk}
        )
        self.assertEqual(response.status_code, 400)

    def test_other_member_cannot_edit_or_delete(self):
        self.client.force_authenticate(self.member)
        url = detail_url(self.comment.pk)
        self.assertEqual(self.client.patch(url, {"content": "x"}).status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.assertTrue(Comment.objects.filter(pk=self.comment.pk).exists())

    def test_project_owner_can_delete_any_comment(self):
        self.client.force_authenticate(self.owner)
        response = self.client.delete(detail_url(self.comment.pk))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(Comment.objects.filter(pk=self.comment.pk).exists())

    def test_put_is_not_allowed(self):
        self.client.force_authenticate(self.author)
        response = self.client.put(
            detail_url(self.comment.pk),
            {"task": self.task.pk, "content": "x"},
        )
        self.assertEqual(response.status_code, 405)

    def test_create_is_rate_limited(self):
        self.client.force_authenticate(self.member)
        with mock.patch("apps.comments.views.notify_task_assignee.delay"):
            statuses = [
                self.client.post(
                    LIST_URL, {"task": self.task.pk, "content": f"c{i}"}
                ).status_code
                for i in range(21)
            ]
        self.assertEqual(statuses[:20], [201] * 20)
        self.assertEqual(statuses[20], 429)


class MentionTests(CommentFixtureMixin, APITestCase):
    def test_sync_mentions_creates_and_removes(self):
        self.comment.content = "Hi @member@test.com and @nobody@test.com"
        self.comment.save()

        self.assertEqual(sync_mentions(self.comment), [self.member.pk])
        self.assertEqual(Mention.objects.filter(comment=self.comment).count(), 1)

        # Already mentioned users are not reported again.
        self.assertEqual(sync_mentions(self.comment), [])

        self.comment.content = "No mentions now"
        self.comment.save()
        sync_mentions(self.comment)
        self.assertEqual(Mention.objects.filter(comment=self.comment).count(), 0)

    def test_creating_comment_with_mention_sends_task(self):
        self.client.force_authenticate(self.author)
        with mock.patch(
            "apps.comments.views.notify_mentioned_users.delay"
        ) as mentioned, mock.patch(
            "apps.comments.views.notify_task_assignee.delay"
        ) as assignee:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(
                    LIST_URL,
                    {"task": self.task.pk, "content": "Look @owner@test.com"},
                )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["mentions"], [self.owner.pk])
        mentioned.assert_called_once_with(response.data["id"], [self.owner.pk])
        assignee.assert_called_once_with(response.data["id"])

    def test_my_mentions_endpoint(self):
        Mention.objects.create(comment=self.comment, user=self.member)
        self.client.force_authenticate(self.member)
        response = self.client.get(LIST_URL + "/my-mentions")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([c["id"] for c in response.data["results"]], [self.comment.pk])

        self.client.force_authenticate(self.owner)
        response = self.client.get(LIST_URL + "/my-mentions")
        self.assertEqual(response.data["count"], 0)


class ReactionTests(CommentFixtureMixin, APITestCase):
    def react(self, kind="like", comment=None):
        comment = comment or self.comment
        return self.client.post(detail_url(comment.pk) + "/react", {"kind": kind})

    def test_react_toggles(self):
        self.client.force_authenticate(self.member)

        response = self.react()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["active"])
        self.assertEqual(response.data["reactions"]["like"], 1)

        response = self.react()
        self.assertFalse(response.data["active"])
        self.assertEqual(response.data["reactions"]["like"], 0)
        self.assertEqual(Reaction.objects.count(), 0)

    def test_different_kinds_are_independent(self):
        self.client.force_authenticate(self.member)
        self.react("like")
        self.react("love")
        self.assertEqual(Reaction.objects.filter(user=self.member).count(), 2)

    def test_unknown_kind_gives_400(self):
        self.client.force_authenticate(self.member)
        self.assertEqual(self.react("angry").status_code, 400)

    def test_outsider_cannot_react(self):
        self.client.force_authenticate(self.outsider)
        self.assertEqual(self.react().status_code, 404)

    def test_reactions_endpoint_counts_everyone(self):
        Reaction.objects.create(comment=self.comment, user=self.member, kind="like")
        Reaction.objects.create(comment=self.comment, user=self.owner, kind="like")
        self.client.force_authenticate(self.author)
        response = self.client.get(detail_url(self.comment.pk) + "/reactions")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["like"], 2)
        self.assertEqual(response.data["sad"], 0)

    def test_react_is_rate_limited(self):
        self.client.force_authenticate(self.member)
        statuses = [self.react().status_code for _ in range(31)]
        self.assertEqual(statuses[30], 429)


class CacheTests(CommentFixtureMixin, APITestCase):
    def test_count_endpoint(self):
        self.client.force_authenticate(self.member)
        response = self.client.get(LIST_URL + "/count", {"task": self.task.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"task": self.task.pk, "count": 1})

    def test_count_requires_task_and_access(self):
        self.client.force_authenticate(self.member)
        self.assertEqual(self.client.get(LIST_URL + "/count").status_code, 400)

        self.client.force_authenticate(self.outsider)
        response = self.client.get(LIST_URL + "/count", {"task": self.task.pk})
        self.assertEqual(response.status_code, 403)

    def test_count_cache_is_reset_by_signals(self):
        self.assertEqual(get_task_comment_count(self.task.pk), 1)

        Comment.objects.create(task=self.task, author=self.member, content="Two")
        self.assertEqual(get_task_comment_count(self.task.pk), 2)

        Comment.objects.filter(task=self.task).first().delete()
        self.assertEqual(get_task_comment_count(self.task.pk), 1)

    def test_count_is_really_served_from_cache(self):
        get_task_comment_count(self.task.pk)
        with self.assertNumQueries(0):
            self.assertEqual(get_task_comment_count(self.task.pk), 1)

    def test_reaction_cache_is_reset_by_signals(self):
        self.assertEqual(get_reaction_summary(self.comment.pk)["like"], 0)
        reaction = Reaction.objects.create(
            comment=self.comment, user=self.member, kind="like"
        )
        self.assertEqual(get_reaction_summary(self.comment.pk)["like"], 1)
        reaction.delete()
        self.assertEqual(get_reaction_summary(self.comment.pk)["like"], 0)


class CeleryTaskTests(CommentFixtureMixin, TestCase):
    def test_notify_mentioned_users(self):
        Mention.objects.create(comment=self.comment, user=self.member)
        Mention.objects.create(comment=self.comment, user=self.author)

        sent = notify_mentioned_users(
            self.comment.pk, [self.member.pk, self.author.pk]
        )

        # The author is not notified about their own mention.
        self.assertEqual(sent, 1)
        self.assertEqual(Notification.objects.filter(user=self.member).count(), 1)
        self.assertEqual(Notification.objects.filter(user=self.author).count(), 0)

    def test_notify_mentioned_users_for_missing_comment(self):
        self.assertEqual(notify_mentioned_users(999999, [self.member.pk]), 0)

    def test_notify_task_assignee(self):
        self.assertTrue(notify_task_assignee(self.comment.pk))
        self.assertEqual(Notification.objects.filter(user=self.member).count(), 1)

    def test_assignee_is_not_notified_about_own_comment(self):
        own = Comment.objects.create(
            task=self.task, author=self.member, content="Mine"
        )
        self.assertFalse(notify_task_assignee(own.pk))
        self.assertEqual(Notification.objects.count(), 0)

    def test_task_without_assignee(self):
        task = Task.objects.create(
            project=self.project, title="Free", created_by=self.owner
        )
        comment = Comment.objects.create(task=task, author=self.author, content="x")
        self.assertFalse(notify_task_assignee(comment.pk))

    def test_daily_digest(self):
        # One comment from `author` on a task assigned to `member` (setUp),
        # plus a comment of the assignee on their own task, which is ignored.
        Comment.objects.create(task=self.task, author=self.member, content="Own")

        self.assertEqual(send_daily_comment_digest(), 1)

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(
            notification.message,
            "1 new comment on your tasks in the last 24 hours.",
        )


class TranslationTests(CommentFixtureMixin, APITestCase):
    def test_error_message_follows_lang_parameter(self):
        self.client.force_authenticate(self.outsider)
        payload = {"task": self.task.pk, "content": "Hi"}

        for lang, expected in (
            ("en", "You are not a participant of this project."),
            ("ru", "Вы не являетесь участником этого проекта."),
            ("kk", "Сіз бұл жобаның қатысушысы емессіз."),
        ):
            response = self.client.post(f"{LIST_URL}?lang={lang}", payload)
            self.assertEqual(response.status_code, 403)
            self.assertEqual(response.data["detail"], expected)

    def test_permission_message_is_translated(self):
        self.client.force_authenticate(self.member)
        response = self.client.delete(
            f"{detail_url(self.comment.pk)}?lang=ru"
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.data["detail"],
            "Изменять этот комментарий может только автор или администратор проекта.",
        )

    def test_notification_uses_language_of_recipient(self):
        self.member.preferred_language = "kk"
        self.member.save()

        notify_task_assignee(self.comment.pk)

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(notification.title, "«Task» тапсырмасына жаңа пікір")

    def test_digest_plural_forms_in_russian(self):
        self.member.preferred_language = "ru"
        self.member.save()
        # `author` already wrote 1 comment in setUpTestData; add more.
        for i in range(4):
            Comment.objects.create(task=self.task, author=self.owner, content=f"c{i}")

        send_daily_comment_digest()

        notification = Notification.objects.get(user=self.member)
        self.assertEqual(notification.title, "Ежедневная сводка комментариев")
        self.assertIn("5 новых комментариев", notification.message)

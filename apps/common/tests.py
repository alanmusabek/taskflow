import json
from io import StringIO
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.core.management import call_command
from django.db import connection
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Notification, Profile, User
from apps.comments.models import Comment, Mention, Reaction
from apps.projects.models import Milestone, Project, ProjectLink
from apps.tasks.models import Label, Task, TimeEntry
from apps.teams.models import Membership, Team, TeamMeeting

from .management.commands.seed import SEED_EMAIL_DOMAIN, SEED_PASSWORD
from .pubsub import build_event, publish_event
from .ratelimit import get_identity, parse_rate, rate_limit


class RateLimitTests(SimpleTestCase):
    def setUp(self) -> None:
        cache.clear()
        self.factory = RequestFactory()

    def test_parse_rate(self) -> None:
        self.assertEqual(parse_rate("5/m"), (5, 60))
        self.assertEqual(parse_rate("2/h"), (2, 3600))
        with self.assertRaises(ValueError):
            parse_rate("five per minute")

    def test_identity(self) -> None:
        request = self.factory.get("/", REMOTE_ADDR="10.0.0.1")
        request.user = AnonymousUser()

        self.assertEqual(get_identity(request, "ip"), "ip:10.0.0.1")
        self.assertEqual(get_identity(request, "user_or_ip"), "ip:10.0.0.1")
        self.assertIsNone(get_identity(request, "user"))  # anonymous: not limited

        request.user = SimpleNamespace(is_authenticated=True, pk=7)
        self.assertEqual(get_identity(request, "user"), "user:7")

    def test_third_request_gets_429(self) -> None:
        @rate_limit(scope="ip", rate="2/m")
        def view(request):
            return "ok"

        request = self.factory.get("/")
        statuses = [getattr(view(request), "status_code", 200) for _ in range(3)]

        self.assertEqual(statuses, [200, 200, 429])

    def test_unknown_scope(self) -> None:
        with self.assertRaises(ValueError):
            rate_limit(scope="everyone", rate="1/m")


class PubSubTests(SimpleTestCase):
    def test_event_is_json(self) -> None:
        event = json.loads(build_event("tasks.created", {"task": 1, "title": "Задача"}))

        self.assertEqual(event["event"], "tasks.created")
        self.assertEqual(event["payload"], {"task": 1, "title": "Задача"})
        self.assertIn("sent_at", event)

    def test_disabled_in_tests(self) -> None:
        self.assertEqual(publish_event("tasks.created", {}), 0)

    @override_settings(PUBSUB_ENABLED=True, PUBSUB_CHANNEL="test:events")
    def test_publish_sends_to_the_channel(self) -> None:
        client = MagicMock()
        client.publish.return_value = 2

        with patch("apps.common.pubsub.get_client", return_value=client):
            listeners = publish_event("accounts.user_registered", {"user": 1})

        self.assertEqual(listeners, 2)
        channel, message = client.publish.call_args.args
        self.assertEqual(channel, "test:events")
        self.assertEqual(json.loads(message)["payload"], {"user": 1})

    def test_listenevents_prints_events(self) -> None:
        events = [{"event": "accounts.email_verified", "payload": {"user": 3}, "sent_at": "now"}]
        out = StringIO()

        with patch(
            "apps.common.management.commands.listenevents.listen_events",
            return_value=iter(events),
        ):
            call_command("listenevents", stdout=out)

        self.assertIn("accounts.email_verified: {'user': 3}", out.getvalue())


class SeedCommandTests(TestCase):
    def run_seed(self, *args: str) -> str:
        out = StringIO()
        call_command("seed", *args, stdout=out, stderr=out)
        return out.getvalue()

    def test_seed_fills_every_model(self) -> None:
        self.run_seed("--users", "6", "--projects", "2", "--tasks", "5", "--random-seed", "1")

        for model in (
            User, Profile, Notification, Project, Milestone, ProjectLink, Team, Membership,
            TeamMeeting, Label, Task, TimeEntry, Comment,
        ):
            self.assertTrue(model.objects.exists(), model.__name__)
        self.assertEqual(User.objects.filter(email__endswith=SEED_EMAIL_DOMAIN).count(), 7)
        self.assertEqual(Task.objects.count(), 10)
        self.assertTrue(User.objects.get(email=f"user1@{SEED_EMAIL_DOMAIN}").check_password(SEED_PASSWORD))

    def test_mentions_and_reactions_are_created(self) -> None:
        self.run_seed("--users", "8", "--projects", "3", "--tasks", "10", "--random-seed", "2")

        self.assertTrue(Mention.objects.exists())
        self.assertTrue(Reaction.objects.exists())

    def test_second_run_needs_clear(self) -> None:
        self.run_seed("--users", "3", "--projects", "1", "--tasks", "2")

        self.assertIn("--clear", self.run_seed("--users", "3", "--projects", "1", "--tasks", "2"))

        self.run_seed("--users", "3", "--projects", "1", "--tasks", "2", "--clear")
        self.assertEqual(Project.objects.count(), 1)
        self.assertEqual(User.objects.count(), 4)

    def test_clear_keeps_real_users(self) -> None:
        real = User.objects.create_user(email="real@example.com", password="x")

        self.run_seed("--users", "3", "--projects", "1", "--tasks", "2")
        self.run_seed("--users", "3", "--projects", "1", "--tasks", "2", "--clear")

        self.assertTrue(User.objects.filter(pk=real.pk).exists())

    def test_no_queries_in_loops(self) -> None:
        # About one INSERT per table: the number doesn't grow with the data.
        with CaptureQueriesContext(connection) as context:
            self.run_seed("--users", "30", "--projects", "6", "--tasks", "10")

        self.assertEqual(Task.objects.count(), 60)
        self.assertLess(len(context), 30)

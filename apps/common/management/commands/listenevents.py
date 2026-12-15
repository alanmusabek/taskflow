"""
python manage.py listenevents

Subscribes to the Redis Pub/Sub channel and prints every event of the project
(registration, verified email, new notification...) the moment it happens.
Stop it with Ctrl+C.
"""

from typing import Any

import redis
from django.conf import settings
from django.core.management.base import BaseCommand, CommandParser

from apps.common.pubsub import listen_events


class Command(BaseCommand):
    help = "Print the live events from the Redis Pub/Sub channel."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--channel",
            default=settings.PUBSUB_CHANNEL,
            help=f"Channel to listen to (default: {settings.PUBSUB_CHANNEL}).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        channel: str = options["channel"]
        self.stdout.write(self.style.SUCCESS(f"Listening to '{channel}'. Press Ctrl+C to stop."))
        try:
            for event in listen_events(channel):
                self.stdout.write(
                    f"[{event['sent_at']}] {event['event']}: {event['payload']}"
                )
        except redis.RedisError as error:
            self.stderr.write(self.style.ERROR(f"Redis is not available: {error}"))
        except KeyboardInterrupt:
            self.stdout.write("Stopped.")

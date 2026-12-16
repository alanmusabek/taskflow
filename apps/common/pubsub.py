"""
Redis Pub/Sub: live events of the project.

publish_event() sends an event to one Redis channel. Every program that listens
to the channel gets it at once (see `python manage.py listenevents`).
If nobody listens, the event is lost: this is for live updates, not for work
that must be done (that is what Celery is for).
"""

import json
import logging
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

import redis
from django.conf import settings


logger = logging.getLogger(__name__)

_client: Optional[redis.Redis] = None


def get_client() -> redis.Redis:
    """One Redis client for the whole process."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.PUBSUB_REDIS_URL, decode_responses=True)
    return _client


def build_event(event: str, payload: dict[str, Any]) -> str:
    """The JSON text of an event: {"event": ..., "payload": ..., "sent_at": ...}."""
    return json.dumps(
        {
            "event": event,
            "payload": payload,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        },
        ensure_ascii=False,
        default=str,
    )


def publish_event(event: str, payload: dict[str, Any]) -> int:
    """
    Send an event to the channel. Returns how many listeners got it.

    A Redis error never breaks the request: the event is only logged.
    """
    if not settings.PUBSUB_ENABLED:
        return 0
    try:
        return get_client().publish(settings.PUBSUB_CHANNEL, build_event(event, payload))
    except redis.RedisError as error:
        logger.warning("Pub/Sub event '%s' was not sent: %s", event, error)
        return 0


def listen_events(channel: Optional[str] = None) -> Iterator[dict[str, Any]]:
    """Yield the events of the channel one by one. Blocks until an event comes."""
    pubsub = get_client().pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(channel or settings.PUBSUB_CHANNEL)
    try:
        for message in pubsub.listen():
            if message["type"] == "message":
                yield json.loads(message["data"])
    finally:
        pubsub.close()

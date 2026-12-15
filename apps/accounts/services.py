"""
Business logic of accounts that uses Redis:
the language of a user, one-time codes, the JWT blacklist, the unread counter
and Pub/Sub events.
"""

import hashlib
import secrets
import time
from typing import Any, Optional

from django.core.cache import cache

from apps.common.pubsub import publish_event

from .models import Notification, User


# ---------------------------------------------------------------- language

LANGUAGE_CACHE_TIMEOUT = 60 * 60 * 24  # 1 day


def language_cache_key(user_id: int | str) -> str:
    return f"accounts:user:{user_id}:lang"


def cache_user_language(user: User) -> None:
    """Keep the language in Redis, so the middleware doesn't read the database."""
    cache.set(language_cache_key(user.pk), user.preferred_language, LANGUAGE_CACHE_TIMEOUT)


def get_user_language(user_id: int | str) -> Optional[str]:
    """Read the language from Redis; on a cache miss read the database once."""
    language: Optional[str] = cache.get(language_cache_key(user_id))
    if language is not None:
        return language

    language = (
        User.objects.filter(pk=user_id)
        .values_list("preferred_language", flat=True)
        .first()
    )
    if language is not None:
        cache.set(language_cache_key(user_id), language, LANGUAGE_CACHE_TIMEOUT)
    return language


# --------------------------------------------------------- one-time password

OTP_VERIFY_EMAIL = "verify_email"
OTP_RESET_PASSWORD = "reset_password"
OTP_PURPOSES = (OTP_VERIFY_EMAIL, OTP_RESET_PASSWORD)
OTP_LENGTH = 6
OTP_TIMEOUT = 5 * 60  # 5 minutes
OTP_MAX_ATTEMPTS = 5


def _otp_key(purpose: str, email: str) -> str:
    return f"accounts:otp:{purpose}:{email.lower()}"


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def create_otp(purpose: str, email: str) -> str:
    """Create a 6-digit code and keep only its hash in Redis."""
    code = f"{secrets.randbelow(10 ** OTP_LENGTH):0{OTP_LENGTH}d}"
    cache.set(_otp_key(purpose, email), _hash(code), OTP_TIMEOUT)
    cache.delete(_otp_key(purpose, email) + ":attempts")
    return code


def verify_otp(purpose: str, email: str, code: str) -> bool:
    """True if the code is right. A code works once; 5 wrong codes delete it."""
    key = _otp_key(purpose, email)
    attempts_key = key + ":attempts"

    stored_hash: Optional[str] = cache.get(key)
    if stored_hash is None:
        return False

    if not secrets.compare_digest(stored_hash, _hash(code)):
        cache.add(attempts_key, 0, OTP_TIMEOUT)
        if cache.incr(attempts_key) >= OTP_MAX_ATTEMPTS:
            cache.delete_many([key, attempts_key])
        return False

    cache.delete_many([key, attempts_key])
    return True


# --------------------------------------------------------- JWT blacklist

def _blacklist_key(jti: str) -> str:
    return f"accounts:jwt:blacklist:{jti}"


def blacklist_token(token: Any) -> None:
    """Keep the token id in Redis until the token would expire anyway."""
    seconds_left = int(token["exp"] - time.time())
    if seconds_left > 0:
        cache.set(_blacklist_key(token["jti"]), 1, seconds_left)


def is_token_blacklisted(token: Any) -> bool:
    return cache.get(_blacklist_key(token["jti"])) is not None


# ------------------------------------------------------ unread notifications

UNREAD_TIMEOUT = 5 * 60  # 5 minutes


def unread_key(user_id: int | str) -> str:
    return f"accounts:user:{user_id}:unread_notifications"


def get_unread_count(user_id: int | str) -> int:
    """The bell icon asks for this on every page, so keep it in Redis."""
    count: Optional[int] = cache.get(unread_key(user_id))
    if count is None:
        count = Notification.objects.filter(user_id=user_id, is_read=False).count()
        cache.set(unread_key(user_id), count, UNREAD_TIMEOUT)
    return count


def invalidate_unread_count(user_id: int | str) -> None:
    cache.delete(unread_key(user_id))


def notify(user: User, title: str, message: str = "") -> Notification:
    """Create a notification for a user. Other apps call this."""
    notification = Notification.objects.create(user=user, title=title, message=message)
    publish_event(
        EVENT_NOTIFICATION_CREATED,
        {"notification": notification.pk, "user": user.pk, "title": title},
    )
    return notification


# ---------------------------------------------------------- Pub/Sub events

EVENT_USER_REGISTERED = "accounts.user_registered"
EVENT_EMAIL_VERIFIED = "accounts.email_verified"
EVENT_USER_DEACTIVATED = "accounts.user_deactivated"
EVENT_NOTIFICATION_CREATED = "accounts.notification_created"


def publish_user_event(event: str, user: User) -> int:
    """Tell the listeners (dashboards, `listenevents`) what happened to a user."""
    return publish_event(event, {"user": user.pk, "email": user.email})

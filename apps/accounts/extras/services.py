from django.core.cache import cache

from apps.accounts.models import Notification

UNREAD_TIMEOUT = 5 * 60  # 5 minutes


def unread_key(user_id) -> str:
    return f"accounts:user:{user_id}:unread_notifications"


def get_unread_count(user_id) -> int:
    """The bell icon asks for this on every page, so keep it in Redis."""
    count = cache.get(unread_key(user_id))
    if count is None:
        count = Notification.objects.filter(user_id=user_id, is_read=False).count()
        cache.set(unread_key(user_id), count, UNREAD_TIMEOUT)
    return count


def invalidate_unread_count(user_id) -> None:
    cache.delete(unread_key(user_id))


def notify(user, title: str, message: str = "") -> Notification:
    """Create a notification for a user. Other apps can call this."""
    return Notification.objects.create(user=user, title=title, message=message)

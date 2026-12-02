from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.accounts.models import Notification

from .services import invalidate_unread_count


@receiver(post_save, sender=Notification)
@receiver(post_delete, sender=Notification)
def reset_unread_count(sender, instance, **kwargs) -> None:
    # Any change to a notification can change the unread number.
    invalidate_unread_count(instance.user_id)

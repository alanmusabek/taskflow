from datetime import timedelta
from smtplib import SMTPException

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from .models import Notification, User
from .services import OTP_TIMEOUT, OTP_VERIFY_EMAIL, create_otp


@shared_task(autoretry_for=(SMTPException, ConnectionError), max_retries=3, retry_backoff=True)
def send_otp_email(email: str, purpose: str, language: str) -> None:
    """On demand: create a one-time code and email it in the user's language."""
    code = create_otp(purpose, email)
    minutes = OTP_TIMEOUT // 60

    with translation.override(language):
        if purpose == OTP_VERIFY_EMAIL:
            subject = _("Verify your TaskFlow email")
        else:
            subject = _("Reset your TaskFlow password")

        message = _(
            "Your code is %(code)s. It expires in %(minutes)s minutes."
        ) % {"code": code, "minutes": minutes}

    send_mail(subject, message, None, [email])


@shared_task(autoretry_for=(SMTPException, ConnectionError), max_retries=3, retry_backoff=True)
def send_welcome_email(user_id: int) -> None:
    """On demand: greet the user after the email is verified."""
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return

    with translation.override(user.preferred_language):
        subject = _("Welcome to TaskFlow!")
        message = _(
            "Hello, %(name)s! Your email is verified. You can now create projects and tasks."
        ) % {"name": user.first_name or user.email}

    send_mail(subject, message, None, [user.email])


@shared_task
def delete_unverified_users() -> int:
    """
    Periodic (every day at 03:00): delete accounts that never verified their
    email. Such accounts block the email address and are usually typos or spam.
    """
    cutoff = timezone.now() - timedelta(days=settings.ACCOUNTS_UNVERIFIED_USER_DAYS)

    users = User.objects.filter(
        is_email_verified=False,
        is_staff=False,
        date_joined__lt=cutoff,
        projects__isnull=True,  # Project.owner is PROTECT, never touch owners
    )
    _total, per_model = users.delete()  # profiles and notifications go too
    return per_model.get(User._meta.label, 0)


@shared_task
def delete_old_read_notifications() -> int:
    """
    Periodic (every day at 03:30): delete notifications that were read
    more than ACCOUNTS_READ_NOTIFICATION_DAYS days ago. One DELETE query.
    """
    cutoff = timezone.now() - timedelta(days=settings.ACCOUNTS_READ_NOTIFICATION_DAYS)
    _total, per_model = Notification.objects.filter(
        is_read=True, created_at__lt=cutoff
    ).delete()
    return per_model.get(Notification._meta.label, 0)

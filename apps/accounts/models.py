from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db.models import (
    CASCADE,
    BooleanField,
    CharField,
    CheckConstraint,
    DateTimeField,
    EmailField,
    ForeignKey,
    Index,
    Model,
    OneToOneField,
    Q,
    TextChoices,
    TextField,
    UniqueConstraint,
)
from django.db.models.functions import Lower
from django.utils.translation import gettext_lazy as _

from .managers import CustomUserManager


class User(AbstractUser):
    """A user of TaskFlow. Logs in with the email, there is no username."""

    class Language(TextChoices):
        ENGLISH = "en", _("English")
        RUSSIAN = "ru", _("Russian")
        KAZAKH = "kk", _("Kazakh")

    NAME_MAX_LENGTH = 150
    LANGUAGE_MAX_LENGTH = 2

    username = None

    email = EmailField(
        _("email address"),
        unique=True,
        help_text=_("Used to log in. Saved in lower case."),
    )
    first_name = CharField(_("first name"), max_length=NAME_MAX_LENGTH)
    last_name = CharField(_("last name"), max_length=NAME_MAX_LENGTH)
    preferred_language = CharField(
        _("preferred language"),
        max_length=LANGUAGE_MAX_LENGTH,
        choices=Language.choices,
        default=Language.ENGLISH,
        help_text=_("Language of the API answers and emails."),
    )
    is_email_verified = BooleanField(
        _("email verified"),
        default=False,
        help_text=_("The user entered the code from the email."),
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = CustomUserManager()

    class Meta:
        ordering = ("id",)
        verbose_name = _("user")
        verbose_name_plural = _("users")
        constraints = [
            # Emily@Example.com and emily@example.com are the same email.
            UniqueConstraint(Lower("email"), name="unique_user_email_lower"),
        ]
        indexes = [
            Index(fields=("is_email_verified", "date_joined"), name="user_verified_joined_idx"),
        ]

    def __str__(self) -> str:
        return self.email

    @property
    def full_name(self) -> str:
        """First and last name, or the email when the name is empty."""
        return f"{self.first_name} {self.last_name}".strip() or self.email


class Profile(Model):
    """Extra information about a user. One profile per user."""

    PHONE_MAX_LENGTH = 20
    POSITION_MAX_LENGTH = 100
    PHONE_REGEX = r"^\+?[0-9 ()-]{7,20}$"

    user = OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="profile",
        verbose_name=_("user"),
    )
    bio = TextField(_("bio"), blank=True, default="")
    phone = CharField(
        _("phone"),
        max_length=PHONE_MAX_LENGTH,
        blank=True,
        default="",
        validators=[RegexValidator(PHONE_REGEX, _("Enter a valid phone number."))],
        help_text=_("For example +7 701 000 00 00."),
    )
    position = CharField(_("position"), max_length=POSITION_MAX_LENGTH, blank=True, default="")
    updated_at = DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        ordering = ("id",)
        verbose_name = _("profile")
        verbose_name_plural = _("profiles")

    def __str__(self) -> str:
        return f"Profile of {self.user}"


class Notification(Model):
    """A message for one user. Other apps create them with services.notify()."""

    TITLE_MAX_LENGTH = 200

    user = ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=CASCADE,
        related_name="notifications",
        verbose_name=_("user"),
    )
    title = CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    message = TextField(_("message"), blank=True, default="")
    is_read = BooleanField(_("read"), default=False)
    created_at = DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")
        get_latest_by = "created_at"
        verbose_name = _("notification")
        verbose_name_plural = _("notifications")
        indexes = [
            # The unread counter: WHERE user_id = ? AND is_read = false
            Index(fields=("user", "is_read"), name="notification_user_read_idx"),
        ]
        constraints = [
            CheckConstraint(
                condition=~Q(title=""),
                name="notification_title_not_empty",
            ),
        ]

    def __str__(self) -> str:
        return self.title

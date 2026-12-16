"""
Serializers of accounts. Every endpoint has its own serializer:
the client sends ids and plain fields, the answer has nested objects.
"""

from typing import Any, Optional

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework.serializers import (
    BooleanField,
    CharField,
    ChoiceField,
    EmailField,
    IntegerField,
    ModelSerializer,
    Serializer,
    ValidationError,
)
from rest_framework_simplejwt.exceptions import InvalidToken
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from .models import Notification, Profile, User
from .services import OTP_LENGTH, is_token_blacklisted


INVALID_CREDENTIALS = _("Invalid email or password.")


def check_password_strength(password: str, user: Optional[User] = None) -> None:
    """The validators from AUTH_PASSWORD_VALIDATORS, as a DRF error."""
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise ValidationError(list(error.messages))


# ======================================================================
# Users
# ======================================================================

class UserShortSerializer(ModelSerializer):
    """A user inside other objects: the author of a comment, a team member..."""

    class Meta:
        model = User
        fields = ("id", "email", "first_name", "last_name")
        read_only_fields = fields


class ProfileShortSerializer(ModelSerializer):
    """A profile inside the user."""

    class Meta:
        model = Profile
        fields = ("bio", "phone", "position")
        read_only_fields = fields


class UserListSerializer(ModelSerializer):
    """GET /users: the numbers are counted by the database (annotate)."""

    projects_count = IntegerField(read_only=True)
    unread_notifications_count = IntegerField(read_only=True)

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "first_name",
            "last_name",
            "preferred_language",
            "is_email_verified",
            "projects_count",
            "unread_notifications_count",
        )
        read_only_fields = fields


class UserDetailSerializer(UserListSerializer):
    """GET /users/<id> and /users/me: + the nested profile."""

    profile = ProfileShortSerializer(read_only=True, allow_null=True)

    class Meta(UserListSerializer.Meta):
        fields = UserListSerializer.Meta.fields + ("is_active", "date_joined", "profile")
        read_only_fields = fields


class UserListQuerySerializer(Serializer):
    """Filters of GET /users: ?is_active=true&preferred_language=ru&search=john."""

    is_active = BooleanField(required=False, allow_null=True, default=None)
    is_email_verified = BooleanField(required=False, allow_null=True, default=None)
    preferred_language = ChoiceField(choices=User.Language.choices, required=False)
    search = CharField(required=False, max_length=100)


class UserRegisterSerializer(ModelSerializer):
    """POST /auth/register. The password goes in and never comes out."""

    password = CharField(write_only=True, style={"input_type": "password"})
    password_confirm = CharField(write_only=True, style={"input_type": "password"})

    class Meta:
        model = User
        fields = (
            "email",
            "first_name",
            "last_name",
            "preferred_language",
            "password",
            "password_confirm",
        )
        extra_kwargs = {
            # The unique check is done by validate_email() after .lower().
            "email": {"validators": []},
        }

    def validate_email(self, value: str) -> str:
        email = value.lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(_("A user with this email already exists."))
        return email

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs["password"] != attrs["password_confirm"]:
            raise ValidationError({"password_confirm": _("Passwords do not match.")})

        user = User(
            email=attrs["email"],
            first_name=attrs.get("first_name", ""),
            last_name=attrs.get("last_name", ""),
        )
        try:
            check_password_strength(attrs["password"], user)
        except ValidationError as error:
            raise ValidationError({"password": error.detail})
        return attrs

    def create(self, validated_data: dict[str, Any]) -> User:
        """create_user(): one INSERT with a hashed password."""
        validated_data.pop("password_confirm")
        return User.objects.create_user(**validated_data)


class UserUpdateSerializer(ModelSerializer):
    """PATCH /users/<id> and /users/me. The email can't be changed."""

    class Meta:
        model = User
        fields = ("first_name", "last_name", "preferred_language")


# ======================================================================
# Login and tokens
# ======================================================================

class LoginSerializer(Serializer):
    """
    POST /auth/login. Only checks the format; the view checks the password
    and gives one 401 error for a wrong email, password or blocked account.
    """

    email = EmailField()
    password = CharField(write_only=True, style={"input_type": "password"})


class RefreshSerializer(TokenRefreshSerializer):
    """POST /auth/token/refresh. A token from logout can't be used again."""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        try:
            token = RefreshToken(attrs["refresh"])
        except Exception:
            raise InvalidToken(_("Token is invalid or expired."))
        if is_token_blacklisted(token):
            raise InvalidToken(_("Token has been revoked."))
        return super().validate(attrs)


class LogoutSerializer(Serializer):
    refresh = CharField()


class EmailSerializer(Serializer):
    email = EmailField()

    def validate_email(self, value: str) -> str:
        return value.lower()


class VerifyEmailSerializer(EmailSerializer):
    code = CharField(min_length=OTP_LENGTH, max_length=OTP_LENGTH)


class PasswordResetConfirmSerializer(VerifyEmailSerializer):
    new_password = CharField(write_only=True, style={"input_type": "password"})

    def validate_new_password(self, value: str) -> str:
        check_password_strength(value)
        return value


# ======================================================================
# Profiles
# ======================================================================

class ProfileListSerializer(ModelSerializer):
    user = UserShortSerializer(read_only=True)

    class Meta:
        model = Profile
        fields = ("id", "user", "position", "updated_at")
        read_only_fields = fields


class ProfileDetailSerializer(ModelSerializer):
    user = UserShortSerializer(read_only=True)

    class Meta:
        model = Profile
        fields = ("id", "user", "bio", "phone", "position", "updated_at")
        read_only_fields = fields


class ProfileQuerySerializer(Serializer):
    """Filters of GET /profiles: ?search=developer."""

    search = CharField(required=False, max_length=100)


class ProfileCreateSerializer(ModelSerializer):
    """POST /profiles: the user is the current one, one profile per user."""

    class Meta:
        model = Profile
        fields = ("bio", "phone", "position")

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        user = self.context["request"].user
        if Profile.objects.filter(user=user).exists():
            raise ValidationError(_("You already have a profile."))
        return attrs


class ProfileUpdateSerializer(ModelSerializer):
    """PATCH /profiles/<id>."""

    class Meta:
        model = Profile
        fields = ("bio", "phone", "position")


# ======================================================================
# Notifications
# ======================================================================

class NotificationListSerializer(ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "title", "is_read", "created_at")
        read_only_fields = fields


class NotificationDetailSerializer(ModelSerializer):
    user = UserShortSerializer(read_only=True)

    class Meta:
        model = Notification
        fields = ("id", "user", "title", "message", "is_read", "created_at")
        read_only_fields = fields


class NotificationQuerySerializer(Serializer):
    """Filters of GET /notifications: ?is_read=false."""

    is_read = BooleanField(required=False, allow_null=True, default=None)


class NotificationCreateSerializer(ModelSerializer):
    """POST /notifications (staff only)."""

    class Meta:
        model = Notification
        fields = ("user", "title", "message")


class NotificationUpdateSerializer(ModelSerializer):
    """PATCH /notifications/<id>: the owner only marks it as read or unread."""

    class Meta:
        model = Notification
        fields = ("is_read",)

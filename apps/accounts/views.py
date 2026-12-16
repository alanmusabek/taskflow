"""
API of accounts: /api/accounts/v1/...

ViewSets with methods written by hand (lecture style): the decorators find the
object and validate the data, DRFResponseMixin builds the answer.
"""

from typing import Any

from django.db.models import Count, Q, QuerySet
from django.utils.translation import gettext as _
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.status import (
    HTTP_200_OK,
    HTTP_201_CREATED,
    HTTP_204_NO_CONTENT,
    HTTP_400_BAD_REQUEST,
    HTTP_401_UNAUTHORIZED,
    HTTP_403_FORBIDDEN,
    HTTP_404_NOT_FOUND,
)
from rest_framework.viewsets import ViewSet
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.abstracts.decorators import (
    find_queryset_object_by_query_pk,
    throttle,
    validate_serializer_data,
)
from apps.abstracts.mixins import DRFResponseMixin
from apps.abstracts.paginators import CustomPageNumberPagination
from apps.common.ratelimit import SCOPE_IP, SCOPE_USER

from .models import Notification, Profile, User
from .permissions import CanCreateNotification, IsAccountOwnerOrAdmin, IsOwnerOrStaff
from .serializers import (
    INVALID_CREDENTIALS,
    EmailSerializer,
    LoginSerializer,
    LogoutSerializer,
    NotificationCreateSerializer,
    NotificationDetailSerializer,
    NotificationListSerializer,
    NotificationQuerySerializer,
    NotificationUpdateSerializer,
    PasswordResetConfirmSerializer,
    ProfileCreateSerializer,
    ProfileDetailSerializer,
    ProfileListSerializer,
    ProfileQuerySerializer,
    ProfileUpdateSerializer,
    RefreshSerializer,
    UserDetailSerializer,
    UserListQuerySerializer,
    UserListSerializer,
    UserRegisterSerializer,
    UserUpdateSerializer,
    VerifyEmailSerializer,
)
from .services import (
    EVENT_EMAIL_VERIFIED,
    EVENT_USER_DEACTIVATED,
    EVENT_USER_REGISTERED,
    OTP_RESET_PASSWORD,
    OTP_VERIFY_EMAIL,
    blacklist_token,
    cache_user_language,
    get_unread_count,
    invalidate_unread_count,
    publish_user_event,
    verify_otp,
)
from .tasks import send_otp_email, send_welcome_email


# The tokens are also sent in these headers, so a client (Postman) can read
# them without parsing the body.
ACCESS_TOKEN_HEADER = "X-Access-Token"
REFRESH_TOKEN_HEADER = "X-Refresh-Token"


def users_with_counts() -> QuerySet[User]:
    """Users + the numbers for the serializers, counted by the database."""
    return (
        User.objects.select_related("profile")
        .annotate(
            projects_count=Count("projects", distinct=True),
            unread_notifications_count=Count(
                "notifications",
                filter=Q(notifications__is_read=False),
                distinct=True,
            ),
        )
        .order_by("id")
    )


def tokens_for(user: User) -> dict[str, str]:
    refresh = RefreshToken.for_user(user)
    refresh["email"] = user.email
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def detail(message: str, status_code: int) -> DRFResponse:
    return DRFResponse(data={"detail": message}, status=status_code)


# ======================================================================
# Registration, login and codes
# ======================================================================

class AuthViewSet(DRFResponseMixin, ViewSet):
    """
    POST /auth/register                  create an account, a code is emailed
    POST /auth/verify-email              confirm the email with the code
    POST /auth/resend-code               email a new code
    POST /auth/login                     get the tokens
    POST /auth/token/refresh             get a new access token
    POST /auth/logout                    blacklist the tokens in Redis
    POST /auth/password-reset            email a code to reset the password
    POST /auth/password-reset/confirm    set a new password with the code
    """

    def get_permissions(self) -> list[BasePermission]:
        if self.action == "logout":
            return [IsAuthenticated()]
        return [AllowAny()]

    @action(methods=("POST",), detail=False, url_path="register", url_name="register")
    @throttle(rate="3/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=UserRegisterSerializer)
    def register(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Create an unverified user and email the 6-digit code."""
        user: User = kwargs["serializer"].save()
        send_otp_email.delay(user.email, OTP_VERIFY_EMAIL, user.preferred_language)
        publish_user_event(EVENT_USER_REGISTERED, user)
        return self.get_drf_response(
            request=request,
            data=users_with_counts().get(pk=user.pk),
            serializer_class=UserDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @action(methods=("POST",), detail=False, url_path="verify-email", url_name="verify-email")
    @throttle(rate="5/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=VerifyEmailSerializer)
    def verify_email(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Mark the email as verified and send the welcome email."""
        data: dict[str, Any] = kwargs["validated_data"]
        user = User.objects.filter(email__iexact=data["email"], is_email_verified=False).first()
        if user is None or not verify_otp(OTP_VERIFY_EMAIL, data["email"], data["code"]):
            return detail(_("Invalid or expired code."), HTTP_400_BAD_REQUEST)

        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])
        send_welcome_email.delay(user.pk)
        publish_user_event(EVENT_EMAIL_VERIFIED, user)
        return detail(_("Email verified. You can log in now."), HTTP_200_OK)

    @action(methods=("POST",), detail=False, url_path="resend-code", url_name="resend-code")
    @throttle(rate="3/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=EmailSerializer)
    def resend_code(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Same answer for every email, so nobody can check who is registered."""
        user = User.objects.filter(
            email__iexact=kwargs["validated_data"]["email"],
            is_email_verified=False,
        ).first()
        if user is not None:
            send_otp_email.delay(user.email, OTP_VERIFY_EMAIL, user.preferred_language)
        return detail(_("If the account exists, a new code has been sent."), HTTP_200_OK)

    @action(methods=("POST",), detail=False, url_path="login", url_name="login")
    @throttle(rate="5/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=LoginSerializer)
    def login(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """
        One error for a wrong email, a wrong password and a blocked account.
        The tokens are in the body and in the X-Access-Token / X-Refresh-Token headers.
        """
        data: dict[str, Any] = kwargs["validated_data"]
        user = User.objects.filter(email__iexact=data["email"]).first()
        if user is None or not user.is_active or not user.check_password(data["password"]):
            return detail(INVALID_CREDENTIALS, HTTP_401_UNAUTHORIZED)
        if not user.is_email_verified:
            return detail(_("Please verify your email first."), HTTP_403_FORBIDDEN)

        tokens = tokens_for(user)
        cache_user_language(user)
        response = DRFResponse(
            data={**tokens, "user": UserDetailSerializer(users_with_counts().get(pk=user.pk)).data},
            status=HTTP_200_OK,
        )
        response[ACCESS_TOKEN_HEADER] = tokens["access"]
        response[REFRESH_TOKEN_HEADER] = tokens["refresh"]
        return response

    @action(methods=("POST",), detail=False, url_path="token/refresh", url_name="token-refresh")
    @throttle(rate="10/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=RefreshSerializer)
    def refresh(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """A new access token. A refresh token from logout gives 401."""
        data: dict[str, Any] = kwargs["validated_data"]
        response = DRFResponse(data=data, status=HTTP_200_OK)
        response[ACCESS_TOKEN_HEADER] = data["access"]
        return response

    @action(methods=("POST",), detail=False, url_path="logout", url_name="logout")
    @throttle(rate="10/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=LogoutSerializer)
    def logout(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Both tokens stay in the Redis blacklist until they would expire."""
        try:
            refresh = RefreshToken(kwargs["validated_data"]["refresh"])
        except TokenError:
            return detail(_("Invalid refresh token."), HTTP_400_BAD_REQUEST)

        if str(refresh["user_id"]) != str(request.user.pk):
            return detail(_("This token belongs to another user."), HTTP_400_BAD_REQUEST)

        blacklist_token(refresh)
        if request.auth is not None:  # the access token of this request
            blacklist_token(request.auth)
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("POST",), detail=False, url_path="password-reset", url_name="password-reset")
    @throttle(rate="3/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=EmailSerializer)
    def password_reset(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        user = User.objects.filter(
            email__iexact=kwargs["validated_data"]["email"],
            is_active=True,
        ).first()
        if user is not None:
            send_otp_email.delay(user.email, OTP_RESET_PASSWORD, user.preferred_language)
        return detail(_("If the account exists, a reset code has been sent."), HTTP_200_OK)

    @action(
        methods=("POST",),
        detail=False,
        url_path="password-reset/confirm",
        url_name="password-reset-confirm",
    )
    @throttle(rate="5/m", key=SCOPE_IP)
    @validate_serializer_data(serializer_class=PasswordResetConfirmSerializer)
    def password_reset_confirm(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        data: dict[str, Any] = kwargs["validated_data"]
        user = User.objects.filter(email__iexact=data["email"], is_active=True).first()
        if user is None or not verify_otp(OTP_RESET_PASSWORD, data["email"], data["code"]):
            return detail(_("Invalid or expired code."), HTTP_400_BAD_REQUEST)

        user.set_password(data["new_password"])
        user.save(update_fields=["password"])
        return detail(_("Password has been changed. You can log in now."), HTTP_200_OK)


# ======================================================================
# Users
# ======================================================================

def visible_users(view: Any, request: DRFRequest) -> QuerySet[User]:
    """Staff see every account, a user sees only their own."""
    users = users_with_counts()
    if request.user.is_staff:
        return users
    return users.filter(pk=request.user.pk)


class UserViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /users?is_active=true&search=john   list (staff: all, user: self)
    GET    /users/{id}                         one user with the profile
    PATCH  /users/{id}                         name or language
    DELETE /users/{id}                         deactivate the account
    GET    /users/me                           the current user
    PATCH  /users/me                           update the current user
    """

    permission_classes = (IsAccountOwnerOrAdmin,)

    @validate_serializer_data(serializer_class=UserListQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        filters: dict[str, Any] = kwargs["validated_data"]
        users = visible_users(self, request)

        for field in ("is_active", "is_email_verified"):
            if filters.get(field) is not None:
                users = users.filter(**{field: filters[field]})
        if filters.get("preferred_language"):
            users = users.filter(preferred_language=filters["preferred_language"])
        if filters.get("search"):
            search: str = filters["search"]
            users = users.filter(
                Q(email__icontains=search)
                | Q(first_name__icontains=search)
                | Q(last_name__icontains=search)
            )

        return self.get_drf_response(
            request=request,
            data=users,
            serializer_class=UserListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @find_queryset_object_by_query_pk(queryset=visible_users, entity_name="User")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        user: User = kwargs["object"]
        self.check_object_permissions(request, user)
        return self.get_drf_response(
            request=request, data=user, serializer_class=UserDetailSerializer
        )

    @throttle(rate="20/m", key=SCOPE_USER)
    @find_queryset_object_by_query_pk(queryset=visible_users, entity_name="User")
    @validate_serializer_data(serializer_class=UserUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self._save_user(request, kwargs["serializer"])

    @find_queryset_object_by_query_pk(queryset=visible_users, entity_name="User")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Soft delete: the row stays, because projects and tasks point to it."""
        user: User = kwargs["object"]
        self.check_object_permissions(request, user)
        user.is_active = False
        user.save(update_fields=["is_active"])
        publish_user_event(EVENT_USER_DEACTIVATED, user)
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("GET",), detail=False, url_path="me", url_name="me")
    def me(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        return self.get_drf_response(
            request=request,
            data=users_with_counts().get(pk=request.user.pk),
            serializer_class=UserDetailSerializer,
        )

    @me.mapping.patch
    @throttle(rate="20/m", key=SCOPE_USER)
    def update_me(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        serializer = UserUpdateSerializer(
            instance=request.user, data=request.data, partial=True
        )
        if not serializer.is_valid():
            return DRFResponse(data=serializer.errors, status=HTTP_400_BAD_REQUEST)
        return self._save_user(request, serializer)

    def _save_user(self, request: DRFRequest, serializer: UserUpdateSerializer) -> DRFResponse:
        user: User = serializer.save()
        cache_user_language(user)  # the middleware reads the language from Redis
        return self.get_drf_response(
            request=request,
            data=users_with_counts().get(pk=user.pk),
            serializer_class=UserDetailSerializer,
        )


# ======================================================================
# Profiles
# ======================================================================

def visible_profiles(view: Any, request: DRFRequest) -> QuerySet[Profile]:
    profiles = Profile.objects.select_related("user").order_by("id")
    if request.user.is_staff:
        return profiles
    return profiles.filter(user=request.user)


class ProfileViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /profiles?search=developer   list (staff: all, user: own)
    POST   /profiles                    create my profile (one per user)
    GET    /profiles/{id}               one profile
    PATCH  /profiles/{id}               update
    DELETE /profiles/{id}               delete
    GET    /profiles/me                 my profile
    """

    permission_classes = (IsOwnerOrStaff,)

    @validate_serializer_data(serializer_class=ProfileQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        profiles = visible_profiles(self, request)
        search: str = kwargs["validated_data"].get("search", "")
        if search:
            profiles = profiles.filter(
                Q(user__email__icontains=search) | Q(position__icontains=search)
            )
        return self.get_drf_response(
            request=request,
            data=profiles,
            serializer_class=ProfileListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="10/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=ProfileCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        profile: Profile = kwargs["serializer"].save(user=request.user)
        return self.get_drf_response(
            request=request,
            data=profile,
            serializer_class=ProfileDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=visible_profiles, entity_name="Profile")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request, data=kwargs["object"], serializer_class=ProfileDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=visible_profiles, entity_name="Profile")
    @validate_serializer_data(serializer_class=ProfileUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        profile: Profile = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request, data=profile, serializer_class=ProfileDetailSerializer
        )

    @find_queryset_object_by_query_pk(queryset=visible_profiles, entity_name="Profile")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("GET",), detail=False, url_path="me", url_name="me")
    def me(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        profile = Profile.objects.select_related("user").filter(user=request.user).first()
        if profile is None:
            return detail(_("You don't have a profile yet."), HTTP_404_NOT_FOUND)
        return self.get_drf_response(
            request=request, data=profile, serializer_class=ProfileDetailSerializer
        )


# ======================================================================
# Notifications
# ======================================================================

def visible_notifications(view: Any, request: DRFRequest) -> QuerySet[Notification]:
    notifications = Notification.objects.select_related("user")
    if request.user.is_staff:
        return notifications
    return notifications.filter(user=request.user)


class NotificationViewSet(DRFResponseMixin, ViewSet):
    """
    GET    /notifications?is_read=false   my notifications
    POST   /notifications                 create (staff only)
    GET    /notifications/{id}            one notification
    PATCH  /notifications/{id}            mark as read / unread
    DELETE /notifications/{id}            delete
    GET    /notifications/unread-count    number of unread (cached in Redis)
    POST   /notifications/mark-all-read   mark all as read
    """

    permission_classes = (IsOwnerOrStaff, CanCreateNotification)

    @validate_serializer_data(serializer_class=NotificationQuerySerializer)
    def list(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        notifications = visible_notifications(self, request)
        is_read = kwargs["validated_data"].get("is_read")
        if is_read is not None:
            notifications = notifications.filter(is_read=is_read)
        return self.get_drf_response(
            request=request,
            data=notifications,
            serializer_class=NotificationListSerializer,
            many=True,
            paginator=CustomPageNumberPagination(),
        )

    @throttle(rate="20/m", key=SCOPE_USER)
    @validate_serializer_data(serializer_class=NotificationCreateSerializer)
    def create(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        notification: Notification = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request,
            data=notification,
            serializer_class=NotificationDetailSerializer,
            status_code=HTTP_201_CREATED,
        )

    @find_queryset_object_by_query_pk(queryset=visible_notifications, entity_name="Notification")
    def retrieve(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        return self.get_drf_response(
            request=request,
            data=kwargs["object"],
            serializer_class=NotificationDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=visible_notifications, entity_name="Notification")
    @validate_serializer_data(serializer_class=NotificationUpdateSerializer)
    def partial_update(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        """Only is_read can be changed; other fields are ignored."""
        self.check_object_permissions(request, kwargs["object"])
        notification: Notification = kwargs["serializer"].save()
        return self.get_drf_response(
            request=request,
            data=notification,
            serializer_class=NotificationDetailSerializer,
        )

    @find_queryset_object_by_query_pk(queryset=visible_notifications, entity_name="Notification")
    def destroy(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        self.check_object_permissions(request, kwargs["object"])
        kwargs["object"].delete()
        return DRFResponse(status=HTTP_204_NO_CONTENT)

    @action(methods=("GET",), detail=False, url_path="unread-count", url_name="unread-count")
    def unread_count(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        return DRFResponse(data={"unread": get_unread_count(request.user.pk)}, status=HTTP_200_OK)

    @action(methods=("POST",), detail=False, url_path="mark-all-read", url_name="mark-all-read")
    def mark_all_read(self, request: DRFRequest, *args: Any, **kwargs: Any) -> DRFResponse:
        updated: int = Notification.objects.filter(
            user=request.user, is_read=False
        ).update(is_read=True)
        # update() doesn't send signals, so reset the cached number here.
        invalidate_unread_count(request.user.pk)
        return DRFResponse(data={"updated": updated}, status=HTTP_200_OK)

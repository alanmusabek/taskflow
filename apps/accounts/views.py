from django.utils.translation import gettext as _
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from apps.common.ratelimit import rate_limit

from .models import User
from .permissions import IsAccountOwnerOrAdmin
from .serializers import (
    EmailSerializer,
    LoginSerializer,
    LogoutSerializer,
    PasswordResetConfirmSerializer,
    RefreshSerializer,
    RegisterSerializer,
    UserSerializer,
    UserUpdateSerializer,
    VerifyEmailSerializer,
)
from .services import (
    OTP_RESET_PASSWORD,
    OTP_VERIFY_EMAIL,
    blacklist_token,
    cache_user_language,
    verify_otp,
)
from .tasks import send_otp_email, send_welcome_email


# ------------------------------------------------------------ User CRUD

class UserViewSet(viewsets.ModelViewSet):
    """
    POST   /users/       register (Create)
    GET    /users/       list: staff see everyone, users see themselves (Read)
    GET    /users/{id}/  retrieve (Read)
    PATCH  /users/{id}/  update name or language (Update)
    DELETE /users/{id}/  deactivate the account (Delete)
    GET    /users/me/    the current user
    """

    http_method_names = ["get", "post", "patch", "delete"]
    filterset_fields = ("is_active", "is_email_verified", "preferred_language")
    search_fields = ("email", "first_name", "last_name")
    ordering_fields = ("email", "date_joined")

    def get_queryset(self):
        if self.request.user.is_staff:
            return User.objects.order_by("id")
        return User.objects.filter(pk=self.request.user.pk)

    def get_permissions(self):
        if self.action == "create":
            return [AllowAny()]
        return [IsAccountOwnerOrAdmin()]

    def get_serializer_class(self):
        if self.action == "create":
            return RegisterSerializer
        if self.action == "partial_update":
            return UserUpdateSerializer
        return UserSerializer

    @rate_limit(scope="ip", rate="3/m")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        user = serializer.save()
        send_otp_email.delay(user.email, OTP_VERIFY_EMAIL, user.preferred_language)

    @rate_limit(scope="user", rate="20/m")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    def perform_update(self, serializer):
        user = serializer.save()
        cache_user_language(user)

    def perform_destroy(self, instance):
        # Soft delete: keep the row because projects and tasks point to it.
        instance.is_active = False
        instance.save(update_fields=["is_active"])

    @action(detail=False, methods=["get"])
    def me(self, request):
        return Response(UserSerializer(request.user).data)


# ---------------------------------------------------- Login / logout (JWT)

class LoginView(TokenObtainPairView):
    serializer_class = LoginSerializer

    @rate_limit(scope="ip", rate="5/m")
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class RefreshView(TokenRefreshView):
    serializer_class = RefreshSerializer

    @rate_limit(scope="ip", rate="10/m")
    def post(self, request, *args, **kwargs):
        return super().post(request, *args, **kwargs)


class LogoutView(APIView):
    @rate_limit(scope="user", rate="10/m")
    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            refresh = RefreshToken(serializer.validated_data["refresh"])
        except TokenError:
            return Response(
                {"detail": _("Invalid refresh token.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if str(refresh["user_id"]) != str(request.user.pk):
            return Response(
                {"detail": _("This token belongs to another user.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        blacklist_token(refresh)
        if request.auth is not None:  # the access token used for this request
            blacklist_token(request.auth)

        return Response(status=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------ Email verification

class VerifyEmailView(APIView):
    permission_classes = [AllowAny]

    @rate_limit(scope="ip", rate="5/m")
    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        code = serializer.validated_data["code"]

        user = User.objects.filter(email__iexact=email, is_email_verified=False).first()
        if user is None or not verify_otp(OTP_VERIFY_EMAIL, email, code):
            return Response(
                {"detail": _("Invalid or expired code.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.is_email_verified = True
        user.save(update_fields=["is_email_verified"])
        send_welcome_email.delay(user.pk)

        return Response({"detail": _("Email verified. You can log in now.")})


class ResendCodeView(APIView):
    permission_classes = [AllowAny]

    @rate_limit(scope="ip", rate="3/m")
    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"],
            is_email_verified=False,
        ).first()
        if user is not None:
            send_otp_email.delay(user.email, OTP_VERIFY_EMAIL, user.preferred_language)

        # Same answer for every email, so nobody can check who is registered.
        return Response({"detail": _("If the account exists, a new code has been sent.")})


# ---------------------------------------------------------- Password reset

class PasswordResetView(APIView):
    permission_classes = [AllowAny]

    @rate_limit(scope="ip", rate="3/m")
    def post(self, request):
        serializer = EmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user = User.objects.filter(
            email__iexact=serializer.validated_data["email"],
            is_active=True,
        ).first()
        if user is not None:
            send_otp_email.delay(user.email, OTP_RESET_PASSWORD, user.preferred_language)

        return Response({"detail": _("If the account exists, a reset code has been sent.")})


class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    @rate_limit(scope="ip", rate="5/m")
    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        user = User.objects.filter(email__iexact=data["email"], is_active=True).first()
        if user is None or not verify_otp(OTP_RESET_PASSWORD, data["email"], data["code"]):
            return Response(
                {"detail": _("Invalid or expired code.")},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user.set_password(data["new_password"])
        user.save(update_fields=["password"])

        return Response({"detail": _("Password has been changed. You can log in now.")})

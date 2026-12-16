import re
from datetime import timedelta
from types import SimpleNamespace

from django.core import mail
from django.core.cache import cache
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from .models import Notification, Profile, User
from .permissions import IsAccountOwnerOrAdmin
from .services import (
    get_unread_count,
    get_user_language,
    language_cache_key,
    notify,
)
from .tasks import delete_old_read_notifications, delete_unverified_users

PASSWORD = "SecurePassword123!"


class BaseTestCase(APITestCase):
    def setUp(self) -> None:
        cache.clear()  # reset OTP codes, blacklist and rate-limit counters

    def create_user(self, email="user@example.com", verified=True, **extra) -> User:
        return User.objects.create_user(
            email=email,
            password=PASSWORD,
            first_name="John",
            last_name="Smith",
            is_email_verified=verified,
            **extra,
        )

    def login(self, email="user@example.com", password=PASSWORD):
        return self.client.post(
            reverse("auth-login"),
            {"email": email, "password": password},
            format="json",
        )

    def last_code(self) -> str:
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


class UserModelTests(BaseTestCase):
    def test_new_user_defaults(self) -> None:
        user = User.objects.create_user(email="new@example.com", password=PASSWORD)

        self.assertEqual(user.preferred_language, "en")
        self.assertFalse(user.is_email_verified)
        self.assertTrue(user.check_password(PASSWORD))

    def test_superuser_is_verified(self) -> None:
        admin = User.objects.create_superuser(email="admin@example.com", password=PASSWORD)

        self.assertTrue(admin.is_email_verified)
        self.assertTrue(admin.is_staff)

    def test_email_is_required(self) -> None:
        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password=PASSWORD)


class RegistrationTests(BaseTestCase):
    url = reverse("auth-register")
    data = {
        "email": "new@example.com",
        "first_name": "John",
        "last_name": "Smith",
        "preferred_language": "ru",
        "password": PASSWORD,
        "password_confirm": PASSWORD,
    }

    def test_register_creates_unverified_user_and_sends_code(self) -> None:
        response = self.client.post(self.url, self.data, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertNotIn("password", response.json())
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.is_email_verified)
        self.assertEqual(len(mail.outbox), 1)

    def test_duplicate_email_is_rejected(self) -> None:
        self.create_user(email="new@example.com")

        response = self.client.post(self.url, self.data, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("email", response.json())

    def test_passwords_must_match(self) -> None:
        data = {**self.data, "password_confirm": "Different123!"}

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("password_confirm", response.json())

    def test_weak_password_is_rejected(self) -> None:
        data = {**self.data, "password": "123", "password_confirm": "123"}

        response = self.client.post(self.url, data, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json())


class EmailVerificationTests(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.client.post(reverse("auth-register"), RegistrationTests.data, format="json")

    def test_correct_code_verifies_email(self) -> None:
        response = self.client.post(
            reverse("auth-verify-email"),
            {"email": "new@example.com", "code": self.last_code()},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.get(email="new@example.com").is_email_verified)
        self.assertEqual(len(mail.outbox), 2)  # code + welcome email

    def test_wrong_code_is_rejected(self) -> None:
        response = self.client.post(
            reverse("auth-verify-email"),
            {"email": "new@example.com", "code": "000000"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.get(email="new@example.com").is_email_verified)

    def test_resend_code_sends_new_email(self) -> None:
        response = self.client.post(
            reverse("auth-resend-code"), {"email": "new@example.com"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 2)


class LoginLogoutTests(BaseTestCase):
    def test_verified_user_gets_tokens(self) -> None:
        self.create_user()

        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertIn("refresh", response.json())
        self.assertEqual(response["X-Access-Token"], response.json()["access"])
        self.assertEqual(response["X-Refresh-Token"], response.json()["refresh"])

    def test_unverified_user_cannot_login(self) -> None:
        self.create_user(verified=False)

        self.assertEqual(self.login().status_code, 403)

    def test_wrong_password(self) -> None:
        self.create_user()

        self.assertEqual(self.login(password="Wrong123!").status_code, 401)

    def test_logout_blacklists_tokens_in_redis(self) -> None:
        self.create_user()
        tokens = self.login().json()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        response = self.client.post(reverse("auth-logout"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(response.status_code, 204)

        # The old access token no longer works.
        self.assertEqual(self.client.get(reverse("user-me")).status_code, 401)

        # The old refresh token no longer works.
        self.client.credentials()
        response = self.client.post(reverse("auth-token-refresh"), {"refresh": tokens["refresh"]}, format="json")
        self.assertEqual(response.status_code, 401)


class UserCrudTests(BaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.other = self.create_user(email="other@example.com")
        self.client.force_authenticate(self.user)

    def test_me(self) -> None:
        response = self.client.get(reverse("user-me"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["email"], "user@example.com")

    def test_user_sees_only_own_account(self) -> None:
        response = self.client.get(reverse("user-list"))

        emails = [user["email"] for user in response.json()["results"]]
        self.assertEqual(emails, ["user@example.com"])

    def test_staff_sees_everyone(self) -> None:
        self.client.force_authenticate(self.create_user(email="staff@example.com", is_staff=True))

        response = self.client.get(reverse("user-list"))

        self.assertEqual(response.json()["count"], 3)

    def test_update_name_and_language(self) -> None:
        response = self.client.patch(
            reverse("user-detail", args=[self.user.pk]),
            {"first_name": "Alan", "preferred_language": "kk", "email": "hack@example.com"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Alan")
        self.assertEqual(self.user.email, "user@example.com")  # email is read-only
        self.assertEqual(cache.get(language_cache_key(self.user.pk)), "kk")

    def test_cannot_update_other_user(self) -> None:
        response = self.client.patch(
            reverse("user-detail", args=[self.other.pk]), {"first_name": "X"}, format="json"
        )

        self.assertEqual(response.status_code, 404)

    def test_delete_deactivates_account(self) -> None:
        response = self.client.delete(reverse("user-detail", args=[self.user.pk]))

        self.assertEqual(response.status_code, 204)
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_anonymous_is_rejected(self) -> None:
        self.client.force_authenticate(None)

        self.assertEqual(self.client.get(reverse("user-me")).status_code, 401)


class PermissionTests(BaseTestCase):
    def test_object_permission(self) -> None:
        user = self.create_user()
        other = self.create_user(email="other@example.com")
        staff = self.create_user(email="staff@example.com", is_staff=True)
        permission = IsAccountOwnerOrAdmin()

        def allowed(request_user, obj) -> bool:
            request = SimpleNamespace(user=request_user)
            return permission.has_object_permission(request, None, obj)

        self.assertTrue(allowed(user, user))
        self.assertFalse(allowed(user, other))
        self.assertTrue(allowed(staff, other))


class PasswordResetTests(BaseTestCase):
    def test_reset_password_with_code(self) -> None:
        self.create_user()

        self.client.post(reverse("auth-password-reset"), {"email": "user@example.com"}, format="json")
        response = self.client.post(
            reverse("auth-password-reset-confirm"),
            {"email": "user@example.com", "code": self.last_code(), "new_password": "BrandNewPass123!"},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.login(password="BrandNewPass123!").status_code, 200)

    def test_unknown_email_gets_same_answer(self) -> None:
        response = self.client.post(reverse("auth-password-reset"), {"email": "nobody@example.com"}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)


class LanguageTests(BaseTestCase):
    def test_language_from_query_parameter(self) -> None:
        response = self.login(email="nobody@example.com", password="x")

        self.assertEqual(response["Content-Language"], "en")
        response = self.client.post(
            reverse("auth-login") + "?lang=ru",
            {"email": "nobody@example.com", "password": "x"},
            format="json",
        )
        self.assertEqual(response["Content-Language"], "ru")
        self.assertEqual(response.json()["detail"], "Неверный email или пароль.")

    def test_language_from_user_profile(self) -> None:
        self.create_user(preferred_language="kk")
        access = self.login().json()["access"]

        response = self.client.get(reverse("user-me"), HTTP_AUTHORIZATION=f"Bearer {access}")

        self.assertEqual(response["Content-Language"], "kk")

    def test_language_from_user_profile_with_jwt_header(self) -> None:
        self.create_user(preferred_language="ru")
        access = self.login().json()["access"]

        response = self.client.get(reverse("user-me"), HTTP_AUTHORIZATION=f"JWT {access}")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Language"], "ru")

    def test_language_is_cached(self) -> None:
        user = self.create_user(preferred_language="ru")

        self.assertEqual(get_user_language(user.pk), "ru")
        with self.assertNumQueries(0):
            self.assertEqual(get_user_language(user.pk), "ru")


class RateLimitTests(BaseTestCase):
    def test_login_is_limited_to_5_per_minute(self) -> None:
        for _ in range(5):
            self.login(password="Wrong123!")

        response = self.login(password="Wrong123!")

        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)


class CeleryTaskTests(BaseTestCase):
    def test_delete_unverified_users(self) -> None:
        old = timezone.now() - timedelta(days=8)
        self.create_user(email="old@example.com", verified=False, date_joined=old)
        self.create_user(email="new@example.com", verified=False)
        self.create_user(email="verified@example.com", date_joined=old)

        deleted = delete_unverified_users()

        self.assertEqual(deleted, 1)
        self.assertFalse(User.objects.filter(email="old@example.com").exists())
        self.assertEqual(User.objects.count(), 2)


class OwnDataTestCase(BaseTestCase):
    """A user, another user and a staff member; requests are made as the user."""

    def setUp(self) -> None:
        super().setUp()
        self.user = self.create_user()
        self.other = self.create_user(email="other@example.com")
        self.staff = self.create_user(email="staff@example.com", is_staff=True)
        self.client.force_authenticate(self.user)


class ProfileTests(OwnDataTestCase):
    url = "/api/accounts/v1/profiles"

    def test_create_profile(self) -> None:
        response = self.client.post(self.url, {"bio": "Backend", "phone": "+7 701 000 00 00"}, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(Profile.objects.get().user, self.user)

    def test_only_one_profile_per_user(self) -> None:
        Profile.objects.create(user=self.user)

        response = self.client.post(self.url, {"bio": "Again"}, format="json")

        self.assertEqual(response.status_code, 400)

    def test_invalid_phone(self) -> None:
        response = self.client.post(self.url, {"phone": "call me"}, format="json")

        self.assertEqual(response.status_code, 400)
        self.assertIn("phone", response.json())

    def test_user_sees_only_own_profile(self) -> None:
        Profile.objects.create(user=self.user)
        other_profile = Profile.objects.create(user=self.other)

        self.assertEqual(self.client.get(self.url).json()["count"], 1)
        self.assertEqual(self.client.get(f"{self.url}/{other_profile.pk}").status_code, 404)

    def test_staff_sees_all_profiles(self) -> None:
        Profile.objects.create(user=self.user)
        Profile.objects.create(user=self.other)
        self.client.force_authenticate(self.staff)

        self.assertEqual(self.client.get(self.url).json()["count"], 2)

    def test_update_and_delete_own_profile(self) -> None:
        profile = Profile.objects.create(user=self.user)

        response = self.client.patch(f"{self.url}/{profile.pk}", {"position": "Developer"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["position"], "Developer")

        self.assertEqual(self.client.delete(f"{self.url}/{profile.pk}").status_code, 204)
        self.assertFalse(Profile.objects.exists())

    def test_me(self) -> None:
        self.assertEqual(self.client.get(f"{self.url}/me").status_code, 404)
        Profile.objects.create(user=self.user, bio="Hi")

        self.assertEqual(self.client.get(f"{self.url}/me").json()["bio"], "Hi")


class NotificationTests(OwnDataTestCase):
    url = "/api/accounts/v1/notifications"

    def test_user_cannot_create_notification(self) -> None:
        response = self.client.post(self.url, {"user": self.user.pk, "title": "Hi"}, format="json")

        self.assertEqual(response.status_code, 403)

    def test_staff_creates_notification(self) -> None:
        self.client.force_authenticate(self.staff)

        response = self.client.post(self.url, {"user": self.user.pk, "title": "Welcome"}, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.user.notifications.count(), 1)

    def test_user_sees_only_own_notifications(self) -> None:
        notify(self.user, "Mine")
        others = notify(self.other, "Not mine")

        self.assertEqual(self.client.get(self.url).json()["count"], 1)
        self.assertEqual(self.client.get(f"{self.url}/{others.pk}").status_code, 404)

    def test_owner_can_only_change_read_status(self) -> None:
        notification = notify(self.user, "Original")

        response = self.client.patch(
            f"{self.url}/{notification.pk}", {"is_read": True, "title": "Changed"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertEqual(notification.title, "Original")

    def test_delete_own_notification(self) -> None:
        notification = notify(self.user, "Bye")

        self.assertEqual(self.client.delete(f"{self.url}/{notification.pk}").status_code, 204)
        self.assertFalse(Notification.objects.exists())

    def test_unread_count_is_cached_and_reset(self) -> None:
        notify(self.user, "One")
        self.assertEqual(self.client.get(f"{self.url}/unread-count").json()["unread"], 1)

        with self.assertNumQueries(0):
            self.assertEqual(get_unread_count(self.user.pk), 1)

        notify(self.user, "Two")  # the signal resets the cached number
        self.assertEqual(get_unread_count(self.user.pk), 2)

    def test_mark_all_read(self) -> None:
        notify(self.user, "One")
        notify(self.user, "Two")

        response = self.client.post(f"{self.url}/mark-all-read")

        self.assertEqual(response.json()["updated"], 2)
        self.assertEqual(get_unread_count(self.user.pk), 0)


class ApiShapeTests(OwnDataTestCase):
    """Versioned URLs, nested objects, counts from annotate, no 500 answers."""

    def test_old_token_endpoints_are_removed(self) -> None:
        # /api/token/ gave tokens to users with an unverified email.
        self.client.force_authenticate(None)
        response = self.client.post("/api/token/", {"email": "user@example.com", "password": PASSWORD})

        self.assertEqual(response.status_code, 404)

    def test_register_saves_email_in_lower_case(self) -> None:
        data = {**RegistrationTests.data, "email": "New.User@Example.COM"}

        response = self.client.post(reverse("auth-register"), data, format="json")

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["email"], "new.user@example.com")

    def test_detail_has_nested_profile_and_counts(self) -> None:
        Profile.objects.create(user=self.user, position="Developer")
        notify(self.user, "One")

        data = self.client.get(reverse("user-me")).json()

        self.assertEqual(data["profile"]["position"], "Developer")
        self.assertEqual(data["unread_notifications_count"], 1)
        self.assertEqual(data["projects_count"], 0)

    def test_user_list_has_no_n_plus_one(self) -> None:
        self.client.force_authenticate(self.staff)
        for number in range(5):
            notify(self.create_user(email=f"u{number}@example.com"), "Hi")

        # count + page with the annotated numbers, whatever the number of users
        with self.assertNumQueries(2):
            response = self.client.get(reverse("user-list"))

        self.assertEqual(response.json()["count"], 8)

    def test_update_me(self) -> None:
        response = self.client.patch(reverse("user-me"), {"last_name": "Musabek"}, format="json")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["last_name"], "Musabek")

    def test_bad_ids_give_400_and_404_not_500(self) -> None:
        url = "/api/accounts/v1/notifications/"

        self.assertEqual(self.client.get(url + "abc").status_code, 400)
        self.assertEqual(self.client.get(url + "99999").status_code, 404)
        self.assertEqual(self.client.get(url + "9" * 30).status_code, 404)

    def test_bad_filter_gives_400(self) -> None:
        response = self.client.get("/api/accounts/v1/notifications?is_read=maybe")

        self.assertEqual(response.status_code, 400)

    def test_put_is_not_allowed(self) -> None:
        response = self.client.put(reverse("user-detail", args=[self.user.pk]), {}, format="json")

        self.assertEqual(response.status_code, 405)


class NotificationCleanupTests(OwnDataTestCase):
    def test_delete_old_read_notifications(self) -> None:
        old = notify(self.user, "Old and read")
        notify(self.user, "Old but unread")
        notify(self.user, "New and read")
        Notification.objects.filter(title__startswith="Old").update(
            created_at=timezone.now() - timedelta(days=31)
        )
        Notification.objects.filter(title__endswith="read").exclude(title__contains="unread").update(is_read=True)

        deleted = delete_old_read_notifications()

        self.assertEqual(deleted, 1)
        self.assertFalse(Notification.objects.filter(pk=old.pk).exists())
        self.assertEqual(Notification.objects.count(), 2)

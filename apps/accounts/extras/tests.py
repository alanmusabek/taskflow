from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.accounts.models import Notification, Profile

from .services import get_unread_count, notify

User = get_user_model()


class BaseTestCase(APITestCase):
    def setUp(self) -> None:
        cache.clear()
        self.user = User.objects.create_user(email="user@example.com", password="SecurePassword123!")
        self.other = User.objects.create_user(email="other@example.com", password="SecurePassword123!")
        self.staff = User.objects.create_user(
            email="staff@example.com", password="SecurePassword123!", is_staff=True
        )
        self.client.force_authenticate(self.user)


class ProfileTests(BaseTestCase):
    url = "/api/accounts/profiles/"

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
        self.assertEqual(self.client.get(f"{self.url}{other_profile.pk}/").status_code, 404)

    def test_staff_sees_all_profiles(self) -> None:
        Profile.objects.create(user=self.user)
        Profile.objects.create(user=self.other)
        self.client.force_authenticate(self.staff)

        self.assertEqual(self.client.get(self.url).json()["count"], 2)

    def test_update_and_delete_own_profile(self) -> None:
        profile = Profile.objects.create(user=self.user)

        response = self.client.patch(f"{self.url}{profile.pk}/", {"position": "Developer"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["position"], "Developer")

        self.assertEqual(self.client.delete(f"{self.url}{profile.pk}/").status_code, 204)
        self.assertFalse(Profile.objects.exists())

    def test_me(self) -> None:
        self.assertEqual(self.client.get(f"{self.url}me/").status_code, 404)
        Profile.objects.create(user=self.user, bio="Hi")

        self.assertEqual(self.client.get(f"{self.url}me/").json()["bio"], "Hi")


class NotificationTests(BaseTestCase):
    url = "/api/accounts/notifications/"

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
        self.assertEqual(self.client.get(f"{self.url}{others.pk}/").status_code, 404)

    def test_owner_can_only_change_read_status(self) -> None:
        notification = notify(self.user, "Original")

        response = self.client.patch(
            f"{self.url}{notification.pk}/", {"is_read": True, "title": "Changed"}, format="json"
        )

        self.assertEqual(response.status_code, 200)
        notification.refresh_from_db()
        self.assertTrue(notification.is_read)
        self.assertEqual(notification.title, "Original")

    def test_delete_own_notification(self) -> None:
        notification = notify(self.user, "Bye")

        self.assertEqual(self.client.delete(f"{self.url}{notification.pk}/").status_code, 204)
        self.assertFalse(Notification.objects.exists())

    def test_unread_count_is_cached_and_reset(self) -> None:
        notify(self.user, "One")
        self.assertEqual(self.client.get(f"{self.url}unread-count/").json()["unread"], 1)

        with self.assertNumQueries(0):
            self.assertEqual(get_unread_count(self.user.pk), 1)

        notify(self.user, "Two")  # the signal resets the cached number
        self.assertEqual(get_unread_count(self.user.pk), 2)

    def test_mark_all_read(self) -> None:
        notify(self.user, "One")
        notify(self.user, "Two")

        response = self.client.post(f"{self.url}mark-all-read/")

        self.assertEqual(response.json()["updated"], 2)
        self.assertEqual(get_unread_count(self.user.pk), 0)

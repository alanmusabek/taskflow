from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = 'apps.accounts'

    def ready(self) -> None:
        # Profile and Notification: admin pages and the unread-count cache signals.
        from .extras import admin, signals  # noqa: F401

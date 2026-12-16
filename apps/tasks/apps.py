from django.apps import AppConfig
from django.utils.translation import gettext_lazy


class TasksConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tasks"
    verbose_name = gettext_lazy("Tasks")

    def ready(self) -> None:
        """Connect the signals of the app."""
        import apps.tasks.signals  # noqa: F401

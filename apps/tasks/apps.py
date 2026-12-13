from django.apps import AppConfig


class TasksConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.tasks"
    verbose_name = "Tasks"

    def ready(self) -> None:
        """Connect the signals of the app."""
        import apps.tasks.signals  # noqa: F401

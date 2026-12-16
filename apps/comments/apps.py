from django.apps import AppConfig


class CommentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.comments"
    label = "comments"

    def ready(self) -> None:
        # Cache invalidation for the comment count and reactions.
        from . import signals  # noqa: F401

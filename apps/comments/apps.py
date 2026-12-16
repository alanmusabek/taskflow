from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class CommentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.comments"
    label = "comments"
    verbose_name = _("Comments")

    def ready(self) -> None:
        # Cache invalidation for the comment count and reactions.
        from . import signals  # noqa: F401

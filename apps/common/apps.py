from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class CommonConfig(AppConfig):
    """Shared code: rate limiter, Redis Pub/Sub, `seed` and `listenevents` commands."""

    name = "apps.common"
    verbose_name = _("Common")

"""Settings for the server: PostgreSQL, no debug, hosts from .env."""

from decouple import config

from settings.base import *  # noqa: F401,F403
from settings.conf import ALLOWED_HOSTS_FROM_ENV


DEBUG = False
ALLOWED_HOSTS = ALLOWED_HOSTS_FROM_ENV

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": config("DB_NAME", cast=str),
        "USER": config("DB_USER", cast=str),
        "PASSWORD": config("DB_PASSWORD", cast=str),
        "HOST": config("DB_HOST", default="localhost", cast=str),
        "PORT": config("DB_PORT", default=5432, cast=int),
    }
}

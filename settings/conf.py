"""
Values from .env and settings of third-party packages.

The layers: .env -> conf.py -> base.py -> env/<ENV_ID>.py
"""

from datetime import timedelta

from celery.schedules import crontab
from decouple import Csv, config


# ----------------------------------------------
# Environment
#
ENV_LOCAL = "local"
ENV_PROD = "prod"
ENV_TEST = "test"
ENV_CHOICES = (ENV_LOCAL, ENV_PROD, ENV_TEST)

ENV_ID: str = config("TASKFLOW_ENV_ID", default=ENV_LOCAL, cast=str)
SECRET_KEY: str = config(
    "SECRET_KEY",
    default="django-insecure-taskflow-dev-key-123456789",
    cast=str,
)
ALLOWED_HOSTS_FROM_ENV: list[str] = config(
    "ALLOWED_HOSTS",
    default="localhost,127.0.0.1",
    cast=Csv(),
)


# ----------------------------------------------
# Redis: cache, rate limit, OTP, language, Pub/Sub
#
REDIS_URL: str = config("REDIS_URL", default="redis://localhost:6379", cast=str)
REDIS_CACHE_DB = 0
REDIS_BROKER_DB = 1
REDIS_RESULT_DB = 2

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"{REDIS_URL}/{REDIS_CACHE_DB}",
        "KEY_PREFIX": "taskflow",
    }
}

# Pub/Sub channel for project events (see apps/common/pubsub.py).
PUBSUB_REDIS_URL = f"{REDIS_URL}/{REDIS_CACHE_DB}"
PUBSUB_CHANNEL = "taskflow:events"
PUBSUB_ENABLED = True


# ----------------------------------------------
# Django REST Framework
#
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.RedisJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    # Our own paginator: ?page=2&page_size=20, at most 100 objects per page.
    "DEFAULT_PAGINATION_CLASS": "apps.abstracts.paginators.CustomPageNumberPagination",
    "PAGE_SIZE": 10,
}


# ----------------------------------------------
# JWT
#
ACCESS_TOKEN_LIFETIME = timedelta(minutes=15)
REFRESH_TOKEN_LIFETIME = timedelta(days=1)
JWT_HEADER_TYPES = ("Bearer", "JWT")

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": ACCESS_TOKEN_LIFETIME,
    "REFRESH_TOKEN_LIFETIME": REFRESH_TOKEN_LIFETIME,
    "SIGNING_KEY": SECRET_KEY,
    # "Authorization: Bearer <token>" (the main one) or "Authorization: JWT <token>".
    "AUTH_HEADER_TYPES": JWT_HEADER_TYPES,
}


# ----------------------------------------------
# Celery
#
CELERY_BROKER_URL = f"{REDIS_URL}/{REDIS_BROKER_DB}"
CELERY_RESULT_BACKEND = f"{REDIS_URL}/{REDIS_RESULT_DB}"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"

CELERY_BEAT_SCHEDULE = {
    "accounts-delete-unverified-users": {
        "task": "apps.accounts.tasks.delete_unverified_users",
        "schedule": crontab(hour=3, minute=0),
    },
    "accounts-delete-old-read-notifications": {
        "task": "apps.accounts.tasks.delete_old_read_notifications",
        "schedule": crontab(hour=3, minute=30),
    },
    "comments-daily-digest": {
        "task": "apps.comments.tasks.send_daily_comment_digest",
        "schedule": crontab(hour=3, minute=0),  # 08:00 in Kazakhstan
    },
    "projects-deadline-reminders": {
        "task": "apps.projects.tasks.send_deadline_reminders",
        "schedule": crontab(hour=4, minute=0),  # 09:00 in Kazakhstan
    },
    "tasks-overdue-digest": {
        "task": "send_overdue_tasks_digest",
        "schedule": crontab(hour=4, minute=0),  # 09:00 in Kazakhstan
    },
    "teams-daily-meetings-digest": {
        "task": "apps.teams.tasks.send_daily_meetings_digest",
        "schedule": crontab(hour=3, minute=0),  # 08:00 in Kazakhstan
    },
}


# ----------------------------------------------
# Accounts
#
ACCOUNTS_UNVERIFIED_USER_DAYS = 7
ACCOUNTS_READ_NOTIFICATION_DAYS = 30

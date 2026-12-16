"""Settings for `python manage.py test`: no Redis, no real Celery worker."""

from settings.base import *  # noqa: F401,F403


DEBUG = False
ALLOWED_HOSTS = ["testserver", "localhost"]

# Tests must not need a running Redis server.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}
PUBSUB_ENABLED = False

# Run Celery tasks immediately inside the test process.
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# Faster password hashing in tests.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

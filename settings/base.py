"""
Settings of Django that are the same in every environment.

Values from .env and settings of third-party packages are in conf.py.
"""

from pathlib import Path

from django.utils.translation import gettext_lazy as _

from settings.conf import *  # noqa: F401,F403
from settings.conf import SECRET_KEY  # noqa: F401


# ----------------------------------------------
# Paths
#
BASE_DIR = Path(__file__).resolve().parent.parent


# ----------------------------------------------
# Apps
#
DJANGO_AND_THIRD_PARTY_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
]
PROJECT_APPS = [
    "apps.common",
    "apps.accounts",
    "apps.projects",
    "apps.teams",
    "apps.tasks",
    "apps.comments",
]
INSTALLED_APPS = DJANGO_AND_THIRD_PARTY_APPS + PROJECT_APPS


# ----------------------------------------------
# Middleware
#
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Chooses the language: ?lang= -> profile (Redis) -> Accept-Language -> en.
    "apps.accounts.middleware.UserLanguageMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "settings.urls"
WSGI_APPLICATION = "settings.wsgi.application"
ASGI_APPLICATION = "settings.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# ----------------------------------------------
# Database (SQLite here, PostgreSQL in env/prod.py)
#
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ----------------------------------------------
# Users and passwords
#
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# ----------------------------------------------
# Internationalization
#
ENGLISH_LANGUAGE_CODE = "en"
RUSSIAN_LANGUAGE_CODE = "ru"
KAZAKH_LANGUAGE_CODE = "kk"
LANGUAGES = [
    (ENGLISH_LANGUAGE_CODE, _("English")),
    (RUSSIAN_LANGUAGE_CODE, _("Russian")),
    (KAZAKH_LANGUAGE_CODE, _("Kazakh")),
]
LANGUAGE_CODE = ENGLISH_LANGUAGE_CODE
USE_I18N = True
# Each app keeps its translations in apps/<app>/locale/.
# Strings from files outside an app (settings/) go here.
LOCALE_PATHS = [BASE_DIR / "locale"]

TIME_ZONE = "UTC"
USE_TZ = True
CELERY_TIMEZONE = TIME_ZONE


# ----------------------------------------------
# Static files
#
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"


# ----------------------------------------------
# Email: printed to the terminal, nothing is really sent
#
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = "TaskFlow <noreply@taskflow.local>"

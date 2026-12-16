"""Chooses the settings module from TASKFLOW_ENV_ID in .env."""

import os

from settings.conf import ENV_CHOICES, ENV_ID


def set_settings_module() -> None:
    """Set DJANGO_SETTINGS_MODULE to settings.env.<ENV_ID>, unless it is already set."""
    assert ENV_ID in ENV_CHOICES, (
        f"TASKFLOW_ENV_ID must be one of {ENV_CHOICES}, not '{ENV_ID}'."
    )
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", f"settings.env.{ENV_ID}")

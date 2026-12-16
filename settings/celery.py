"""The Celery app. The worker loads the same settings as manage.py."""

from celery import Celery

from settings.environment import set_settings_module


set_settings_module()

app = Celery("taskflow")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

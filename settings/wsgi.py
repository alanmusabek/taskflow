"""WSGI entry point for the server."""

from django.core.wsgi import get_wsgi_application

from settings.environment import set_settings_module


set_settings_module()
application = get_wsgi_application()

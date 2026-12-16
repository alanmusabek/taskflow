"""ASGI entry point for the server."""

from django.core.asgi import get_asgi_application

from settings.environment import set_settings_module


set_settings_module()
application = get_asgi_application()

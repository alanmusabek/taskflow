from django.conf import settings
from django.utils import translation
from django.utils.cache import patch_vary_headers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken

from .services import get_user_language


class UserLanguageMiddleware:
    """
    Choose the language of every request:
      1. ?lang=ru in the URL
      2. the logged-in user's preferred_language (read from Redis)
      3. the Accept-Language header
      4. English (LANGUAGE_CODE)
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.supported = {code for code, _name in settings.LANGUAGES}

    def __call__(self, request):
        language = self.get_language(request)
        translation.activate(language)
        request.LANGUAGE_CODE = language

        response = self.get_response(request)

        response.headers.setdefault("Content-Language", language)
        patch_vary_headers(response, ("Accept-Language", "Authorization"))
        return response

    def get_language(self, request) -> str:
        language = request.GET.get("lang")
        if language in self.supported:
            return language

        user_id = self.get_user_id(request)
        if user_id is not None:
            language = get_user_language(user_id)
            if language in self.supported:
                return language

        return translation.get_language_from_request(request)

    def get_user_id(self, request):
        # JWT users: DRF authenticates them only inside the view, which is
        # after middleware, so read the user id from the token ourselves.
        header = request.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            try:
                return AccessToken(header.removeprefix("Bearer "))["user_id"]
            except (TokenError, KeyError):
                return None

        # Session users (admin panel, browsable API).
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return user.pk
        return None

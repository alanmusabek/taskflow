from typing import Any, Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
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

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response
        self.supported = {code for code, _name in settings.LANGUAGES}

    def __call__(self, request: HttpRequest) -> HttpResponse:
        language = self.get_language(request)
        translation.activate(language)
        request.LANGUAGE_CODE = language

        response = self.get_response(request)

        response.headers.setdefault("Content-Language", language)
        patch_vary_headers(response, ("Accept-Language", "Authorization"))
        return response

    def get_language(self, request: HttpRequest) -> str:
        language = request.GET.get("lang")
        if language in self.supported:
            return language

        user_id = self.get_user_id(request)
        if user_id is not None:
            language = get_user_language(user_id)
            if language in self.supported:
                return language

        return translation.get_language_from_request(request)

    def get_user_id(self, request: HttpRequest) -> Any | None:
        # JWT users: DRF authenticates them only inside the view, which is
        # after middleware, so read the user id from the token ourselves.
        # Both "Bearer <token>" and "JWT <token>" are accepted, as in SIMPLE_JWT.
        parts = request.headers.get("Authorization", "").split()
        if len(parts) == 2 and parts[0] in settings.JWT_HEADER_TYPES:
            try:
                return AccessToken(parts[1])["user_id"]
            except (TokenError, KeyError):
                return None

        # Session users (admin panel, browsable API).
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            return user.pk
        return None

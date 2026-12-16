from django.utils.translation import gettext_lazy as _
from rest_framework_simplejwt.tokens import Token
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import InvalidToken

from .services import is_token_blacklisted


class RedisJWTAuthentication(JWTAuthentication):
    """JWT authentication that also rejects tokens blacklisted on logout."""

    def get_validated_token(self, raw_token: bytes) -> Token:
        token = super().get_validated_token(raw_token)
        if is_token_blacklisted(token):
            raise InvalidToken(_("Token has been revoked."))
        return token

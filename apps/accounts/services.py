import hashlib
import secrets
import time

from django.core.cache import cache

from .models import User

# ---------------------------------------------------------------- language

LANGUAGE_CACHE_TIMEOUT = 60 * 60 * 24  # 1 day


def language_cache_key(user_id) -> str:
    return f"accounts:user:{user_id}:lang"


def cache_user_language(user: User) -> None:
    cache.set(
        language_cache_key(user.pk),
        user.preferred_language,
        LANGUAGE_CACHE_TIMEOUT,
    )


def get_user_language(user_id) -> str | None:
    """Read the language from Redis; on a cache miss read the DB once."""
    language = cache.get(language_cache_key(user_id))
    if language is not None:
        return language

    language = (
        User.objects.filter(pk=user_id)
        .values_list("preferred_language", flat=True)
        .first()
    )
    if language is not None:
        cache.set(language_cache_key(user_id), language, LANGUAGE_CACHE_TIMEOUT)
    return language


# --------------------------------------------------------- one-time password

OTP_VERIFY_EMAIL = "verify_email"
OTP_RESET_PASSWORD = "reset_password"
OTP_TIMEOUT = 5 * 60  # 5 minutes
OTP_MAX_ATTEMPTS = 5


def _otp_key(purpose: str, email: str) -> str:
    return f"accounts:otp:{purpose}:{email.lower()}"


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def create_otp(purpose: str, email: str) -> str:
    """Create a 6-digit code and keep only its hash in Redis."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    cache.set(_otp_key(purpose, email), _hash(code), OTP_TIMEOUT)
    cache.delete(_otp_key(purpose, email) + ":attempts")
    return code


def verify_otp(purpose: str, email: str, code: str) -> bool:
    key = _otp_key(purpose, email)
    attempts_key = key + ":attempts"

    stored_hash = cache.get(key)
    if stored_hash is None:
        return False

    if not secrets.compare_digest(stored_hash, _hash(code)):
        cache.add(attempts_key, 0, OTP_TIMEOUT)
        if cache.incr(attempts_key) >= OTP_MAX_ATTEMPTS:
            cache.delete_many([key, attempts_key])
        return False

    # A code can be used only once.
    cache.delete_many([key, attempts_key])
    return True


# --------------------------------------------------------- JWT blacklist

def _blacklist_key(jti: str) -> str:
    return f"accounts:jwt:blacklist:{jti}"


def blacklist_token(token) -> None:
    """Keep the token id in Redis until the token would expire anyway."""
    seconds_left = int(token["exp"] - time.time())
    if seconds_left > 0:
        cache.set(_blacklist_key(token["jti"]), 1, seconds_left)


def is_token_blacklisted(token) -> bool:
    return cache.get(_blacklist_key(token["jti"])) is not None

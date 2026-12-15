"""
The only rate limiter of the project. The counters are in Redis.

Usage on a view method or a function view:

    @rate_limit(scope="user_or_ip", rate="10/m")
    def create(self, request, *args, **kwargs): ...
"""

import time
from functools import wraps
from typing import Any, Callable, Optional

from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from django.utils.translation import gettext as _


SCOPE_USER = "user"
SCOPE_IP = "ip"
SCOPE_USER_OR_IP = "user_or_ip"
SCOPES = (SCOPE_USER, SCOPE_IP, SCOPE_USER_OR_IP)
PERIODS = {"s": 1, "m": 60, "h": 3600}
CACHE_KEY_PREFIX = "ratelimit"
HTTP_429_TOO_MANY_REQUESTS = 429


def parse_rate(rate: str) -> tuple[int, int]:
    """Turn "5/m" into (5, 60): 5 requests per 60 seconds."""
    try:
        count, period = rate.split("/")
        return int(count), PERIODS[period]
    except (ValueError, KeyError):
        raise ValueError(f"Invalid rate: '{rate}'. Use '<number>/s', '/m' or '/h'.")


def get_client_ip(request: HttpRequest) -> str:
    """The IP address of the client."""
    return request.META.get("REMOTE_ADDR", "unknown")


def get_identity(request: HttpRequest, scope: str) -> Optional[str]:
    """Who is making the request. None means "do not limit this request"."""
    user = getattr(request, "user", None)
    is_authenticated = user is not None and user.is_authenticated

    if scope == SCOPE_IP:
        return f"ip:{get_client_ip(request)}"
    if is_authenticated:
        return f"user:{user.pk}"
    if scope == SCOPE_USER_OR_IP:
        return f"ip:{get_client_ip(request)}"
    return None


def too_many_requests_response(retry_after: int) -> JsonResponse:
    """The 429 answer with the number of seconds to wait."""
    response = JsonResponse(
        {
            "detail": _("Too many requests. Try again in %(seconds)s seconds.")
            % {"seconds": retry_after},
            "retry_after": retry_after,
        },
        status=HTTP_429_TOO_MANY_REQUESTS,
        json_dumps_params={"ensure_ascii": False},
    )
    response["Retry-After"] = str(retry_after)
    return response


def rate_limit(scope: str = SCOPE_USER_OR_IP, rate: str = "60/m") -> Callable:
    """
    Limit how often a view can be called.

    scope: "user", "ip" or "user_or_ip"
    rate: "<number>/s", "<number>/m" or "<number>/h"
    """
    if scope not in SCOPES:
        raise ValueError(f"Invalid scope '{scope}'. Use one of {SCOPES}.")
    limit, period = parse_rate(rate)

    def decorator(view_func: Callable) -> Callable:
        @wraps(view_func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            # A function view gets (request, ...), a method gets (self, request, ...).
            request = args[0] if hasattr(args[0], "META") else args[1]

            identity = get_identity(request, scope)
            if identity is None:
                return view_func(*args, **kwargs)

            window = int(time.time() // period)
            key = (
                f"{CACHE_KEY_PREFIX}:{view_func.__module__}."
                f"{view_func.__qualname__}:{identity}:{window}"
            )
            cache.add(key, 0, timeout=period)
            try:
                count = cache.incr(key)
            except ValueError:
                # The key expired between add() and incr().
                cache.set(key, 1, timeout=period)
                count = 1

            if count > limit:
                return too_many_requests_response(period - int(time.time()) % period)
            return view_func(*args, **kwargs)

        return wrapper

    return decorator

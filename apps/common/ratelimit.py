import time
from functools import wraps

from django.core.cache import cache
from django.http import JsonResponse
from django.utils.translation import gettext as _

SCOPES = ("user", "ip", "user_or_ip")
PERIODS = {"s": 1, "m": 60, "h": 3600}


def parse_rate(rate: str) -> tuple[int, int]:
    """TURN "5/m" into (5, 60): 5 requests per 60 seconds. """
    try:
        count, period = rate.split("/")
        return int(count), PERIODS[period]
    except(ValueError, KeyError):
        raise ValueError(f"Invalid rate: '{rate}'. Use '<number/s', '/m' or '/h'.")

def get_client_ip(request) -> str:
    return request.META.get("REMOTE_ADDR", "unknown")

def get_identity(request, scope: str) -> str | None:
    """Who is making the request. None means "do not limit this request"."""
    user =  getattr(request, "user", None)
    is_authenticated = user is not None and user.is_authenticated

    if scope == "ip":
        return f"ip:{get_client_ip(request)}"
    if is_authenticated:
        return f"user:{user.pk}"
    if scope == "user_or_ip":
        return f"ip:{get_client_ip(request)}"

    return None

def rate_limit(scope: str = "user_or_ip", rate: str = "60/m"):
    """
    Limit how often a view can be called.

    scope: "user", "ip", or "user_or_ip"
    rate: "<number>/s", "<number>/m", or "<number>/h" 
    """

    if scope not in SCOPES:
        raise ValueError(f"Invalid scope '{scope}'. Use one of {SCOPES}.")
    limit, period = parse_rate(rate)

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(*args, **kwargs):
            request = args[0] if hasattr(args[0], "META") else args[1]

            identity = get_identity(request, scope)
            if identity is None:
                return view_func(*args, **kwargs)
            
            window = int(time.time()//period)
            key = f"ratelimit:{view_func.__module__}.{view_func.__qualname__}:{identity}:{window}"
            
            cache.add(key, 0, timeout=period)

            try:
                count = cache.incr(key)
            except ValueError:
                # The key expired between add() and incr().
                cache.set(key, 1, timeout=period)
                count = 1

            if count > limit:
                retry_after = period - int(time.time()) % period
                response = JsonResponse(
                    {
                        "detail": _(
                            "Too many requests. Try again in %(seconds)s seconds."
                        ) % {"seconds": retry_after}
                    },
                    status=429,
                    json_dumps_params={"ensure_ascii": False},
                )
                response["Retry-After"] = str(retry_after)
                return response

            return view_func(*args, **kwargs)

        return wrapper

    return decorator

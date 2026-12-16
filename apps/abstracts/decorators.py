# Python modules
from functools import wraps
from typing import Any, Callable, Optional, Type, TypeVar

# Django modules
from django.db.models import Model, Manager, QuerySet
from django.utils.translation import gettext

# Django REST Framework
from rest_framework.request import Request as DRFRequest
from rest_framework.response import Response as DRFResponse
from rest_framework.serializers import Serializer
from rest_framework.status import (
    HTTP_400_BAD_REQUEST,
    HTTP_404_NOT_FOUND,
)

# Project modules
from apps.common.ratelimit import SCOPE_USER_OR_IP, rate_limit


T = TypeVar("T", bound=Model)

# The biggest id a BigAutoField can hold. A bigger number in the URL is a 404,
# not an OverflowError (500) from the database driver.
MAX_OBJECT_ID = 2 ** 63 - 1


def validate_serializer_data(
    serializer_class: Type[Serializer],
    many: bool = False,
) -> Callable:
    """Decorator to preprocess the request data validation."""

    def decorator(
        func: Callable[[DRFRequest, tuple[Any, ...], dict[Any, Any]], DRFResponse],
    ) -> Callable:

        @wraps(func)
        def wrapper(
            self: Any,
            request: DRFRequest,
            *args: tuple[Any, ...],
            **kwargs: dict[Any, Any],
        ) -> DRFResponse:
            """Validate the request data using the provided serializer class."""
            local_context: dict[str, Any] = {"request": request}

            if request.method in ("POST", "PUT", "PATCH"):
                data = request.data
            else:
                data = request.query_params

            if "pk" in kwargs:
                local_context["pk"] = int(kwargs["pk"])

            if "object" in kwargs:
                local_context["object"] = kwargs["object"]

            serializer: Serializer = serializer_class(
                instance=local_context.get("object"),
                data=data,
                context=local_context,
                many=many,
                partial=request.method == "PATCH"
            )
            if serializer.is_valid():
                kwargs["validated_data"] = serializer.validated_data.copy()
                kwargs["serializer"] = serializer
                return func(self, request, *args, **kwargs)
            else:
                return DRFResponse(
                    data=serializer.errors,
                    status=HTTP_400_BAD_REQUEST,
                )

        return wrapper

    return decorator


QuerysetSource = QuerySet[T] | Manager[T] | Callable[[Any, DRFRequest], QuerySet[T]]


def find_queryset_object_by_query_pk(
    queryset: QuerysetSource,
    entity_name: str,
) -> Callable:
    """
    Decorator to find an object by its primary key in the queryset.

    - queryset: a QuerySet, or a function (view, request) -> QuerySet when the
      objects depend on the user (others' objects then give 404, not 403).
    - entity_name: The name of the entity which will be used in the error message.
    """

    def decorator(
        func: Callable[[DRFRequest, tuple[Any, ...], dict[Any, Any]], DRFResponse],
    ) -> Callable:

        @wraps(func)
        def wrapper(
            self,
            request: DRFRequest,
            *args: tuple[Any, ...],
            **kwargs: dict[Any, Any],
        ) -> DRFResponse:
            """Get the object from the queryset and pass it to the view; 404 if it is not found."""
            pk: Optional[str] = kwargs.get("pk", None)
            if not pk:
                return DRFResponse(
                    data={
                        "details": [
                            gettext("%(entity)s ID is required.") % {"entity": entity_name}
                        ]
                    },
                    status=HTTP_400_BAD_REQUEST,
                )

            if not pk.isdigit():
                return DRFResponse(
                    data={
                        "details": [
                            gettext("%(entity)s ID must be a number.") % {"entity": entity_name}
                        ]
                    },
                    status=HTTP_400_BAD_REQUEST,
                )
            source: QuerySet[T] | Manager[T] = (
                queryset(self, request) if callable(queryset) else queryset
            )
            try:
                if int(pk) > MAX_OBJECT_ID:
                    raise source.model.DoesNotExist
                kwargs["object"] = source.get(pk=pk)
            except source.model.DoesNotExist:
                return DRFResponse(
                    data={
                        "details": [
                            gettext("%(entity)s with ID %(pk)s hasn't been found.")
                            % {"entity": entity_name, "pk": pk}
                        ]
                    },
                    status=HTTP_404_NOT_FOUND,
                )
            except source.model.MultipleObjectsReturned:
                return DRFResponse(
                    data={
                        "details": [
                            gettext("Multiple %(entity)s objects returned for ID %(pk)s.")
                            % {"entity": entity_name, "pk": pk}
                        ],
                    },
                    status=HTTP_400_BAD_REQUEST,
                )
            return func(self, request, *args, **kwargs)

        return wrapper

    return decorator


def throttle(rate: str, key: str = SCOPE_USER_OR_IP) -> Callable:
    """
    Decorator to limit the number of requests to an endpoint.

    The project has one rate limiter (apps/common/ratelimit.py, counters in Redis).
    This name is kept for the ViewSets that use the lecture style.
    """
    return rate_limit(scope=key, rate=rate)

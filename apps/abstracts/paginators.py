from rest_framework.pagination import (
    CursorPagination,
    PageNumberPagination,
)


class CustomPageNumberPagination(PageNumberPagination):
    """Pages by number: ?page=2&page_size=20"""

    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


class CustomCursorPagination(CursorPagination):
    """Pages by cursor: ?cursor=cD0xNg%3D%3D"""

    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-id"

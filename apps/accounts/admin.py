from datetime import timedelta
from typing import Any, Optional

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _, ngettext

from .models import Notification, Profile, User
from .services import invalidate_unread_count


admin.site.site_header = _("TaskFlow administration")
admin.site.site_title = _("TaskFlow admin")
admin.site.index_title = _("Projects, teams, tasks and comments")


class JoinedRecentlyFilter(admin.SimpleListFilter):
    """Users by the date of registration."""

    title = _("joined")
    parameter_name = "joined"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [
            ("today", _("Today")),
            ("week", _("Last 7 days")),
            ("month", _("Last 30 days")),
        ]

    def queryset(self, request: HttpRequest, queryset: QuerySet[User]) -> Optional[QuerySet[User]]:
        days = {"today": 1, "week": 7, "month": 30}.get(self.value() or "")
        if days is None:
            return queryset
        return queryset.filter(date_joined__gte=timezone.now() - timedelta(days=days))


class ProfileInline(admin.StackedInline):
    model = Profile
    can_delete = False
    fields = ("position", "phone", "bio")
    verbose_name_plural = _("profile")


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    model = User
    inlines = (ProfileInline,)

    list_display = (
        "email",
        "first_name",
        "last_name",
        "preferred_language",
        "is_email_verified",
        "is_staff",
        "is_active",
        "projects_count",
        "date_joined",
    )
    list_display_links = ("email",)
    list_filter = (
        JoinedRecentlyFilter,
        "is_staff",
        "is_active",
        "is_superuser",
        "is_email_verified",
        "preferred_language",
    )
    search_fields = ("email", "first_name", "last_name")
    ordering = ("email",)
    readonly_fields = ("last_login", "date_joined")
    list_per_page = 25
    actions = ("mark_email_verified", "deactivate_users")

    fieldsets = (
        (None, {"fields": ("email", "password")}),
        (
            _("Personal information"),
            {"fields": ("first_name", "last_name", "preferred_language")},
        ),
        (
            _("Permissions"),
            {
                "fields": (
                    "is_active",
                    "is_email_verified",
                    "is_staff",
                    "is_superuser",
                    "groups",
                    "user_permissions",
                ),
                "classes": ("collapse",),
            },
        ),
        (_("Important dates"), {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "usable_password",
                    "password1",
                    "password2",
                ),
            },
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[User]:
        # One query with the number of projects instead of one per row.
        return super().get_queryset(request).annotate(_projects_count=Count("projects"))

    @admin.display(description=_("projects"), ordering="_projects_count")
    def projects_count(self, obj: User) -> int:
        return obj._projects_count

    @admin.action(description=_("Mark email as verified"))
    def mark_email_verified(self, request: HttpRequest, queryset: QuerySet[User]) -> None:
        updated = queryset.update(is_email_verified=True)
        self.message_user(
            request,
            ngettext("%d user was verified.", "%d users were verified.", updated) % updated,
        )

    @admin.action(description=_("Deactivate selected users"))
    def deactivate_users(self, request: HttpRequest, queryset: QuerySet[User]) -> None:
        # Never block yourself by mistake.
        updated = queryset.exclude(pk=request.user.pk).update(is_active=False)
        self.message_user(
            request,
            ngettext("%d user was deactivated.", "%d users were deactivated.", updated) % updated,
        )

    def has_delete_permission(self, request: HttpRequest, obj: Optional[User] = None) -> bool:
        # Projects and tasks point to users: deactivate instead of deleting.
        return request.user.is_superuser


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "position", "phone", "updated_at")
    list_select_related = ("user",)
    search_fields = ("user__email", "user__first_name", "user__last_name", "position")
    list_filter = ("position",)
    readonly_fields = ("updated_at",)
    autocomplete_fields = ("user",)
    fieldsets = (
        (None, {"fields": ("user",)}),
        (_("About"), {"fields": ("position", "phone", "bio")}),
        (_("Dates"), {"fields": ("updated_at",), "classes": ("collapse",)}),
    )


class UnreadOldFilter(admin.SimpleListFilter):
    """Notifications nobody has read for a long time."""

    title = _("state")
    parameter_name = "state"

    def lookups(self, request: HttpRequest, model_admin: Any) -> list[tuple[str, str]]:
        return [
            ("unread", _("Unread")),
            ("unread_old", _("Unread for more than 7 days")),
        ]

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[Notification]
    ) -> Optional[QuerySet[Notification]]:
        if self.value() == "unread":
            return queryset.filter(is_read=False)
        if self.value() == "unread_old":
            week_ago = timezone.now() - timedelta(days=7)
            return queryset.filter(Q(is_read=False) & Q(created_at__lt=week_ago))
        return queryset


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "is_read", "created_at")
    list_display_links = ("title",)
    list_editable = ("is_read",)
    list_select_related = ("user",)
    list_filter = (UnreadOldFilter, "is_read", "created_at")
    search_fields = ("title", "message", "user__email")
    date_hierarchy = "created_at"
    readonly_fields = ("created_at",)
    autocomplete_fields = ("user",)
    actions = ("mark_read",)
    fieldsets = (
        (None, {"fields": ("user", "title", "message")}),
        (_("State"), {"fields": ("is_read", "created_at")}),
    )

    @admin.action(description=_("Mark as read"))
    def mark_read(self, request: HttpRequest, queryset: QuerySet[Notification]) -> None:
        user_ids = set(queryset.values_list("user_id", flat=True))
        updated = queryset.update(is_read=True)
        for user_id in user_ids:  # update() doesn't send signals
            invalidate_unread_count(user_id)
        self.message_user(
            request,
            ngettext(
                "%d notification was marked as read.",
                "%d notifications were marked as read.",
                updated,
            )
            % updated,
        )

    def get_readonly_fields(
        self, request: HttpRequest, obj: Optional[Notification] = None
    ) -> tuple[str, ...]:
        # The text of a sent notification stays as it was; it can only be marked read.
        if obj is not None:
            return ("user", "title", "message", "created_at")
        return self.readonly_fields

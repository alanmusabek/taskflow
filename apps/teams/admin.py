from django.contrib import admin
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import Membership, Team, TeamMeeting


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0
    fields = ("user", "role", "joined_at")
    readonly_fields = ("joined_at",)
    autocomplete_fields = ("user",)


class TeamMeetingInline(admin.TabularInline):
    model = TeamMeeting
    extra = 0
    fields = ("title", "scheduled_at", "created_by")
    autocomplete_fields = ("created_by",)


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "project", "members_count", "created_at")
    list_filter = ("project", "created_at")
    search_fields = ("name", "project__name")
    list_select_related = ("project",)
    fieldsets = (
        (_("General information"), {"fields": ("id", "name", "description", "project")}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")
    inlines = (MembershipInline, TeamMeetingInline)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Team]:
        """members_count with one query for the whole page (no N+1)."""
        return super().get_queryset(request).annotate(members_total=Count("membership"))

    @admin.display(description=_("members"), ordering="members_total")
    def members_count(self, obj: Team) -> int:
        return obj.members_total


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "team", "role", "joined_at")
    list_filter = ("role", "team__project")
    search_fields = ("user__email", "team__name")
    list_select_related = ("user", "team")
    autocomplete_fields = ("user", "team")
    fieldsets = (
        (_("General information"), {"fields": ("id", "team", "user", "role")}),
        (
            _("Date and time information"),
            {"fields": ("joined_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "joined_at")
    actions = ("make_lead", "make_member")

    @admin.action(description=_("Make selected members team leads"))
    def make_lead(self, request: HttpRequest, queryset: QuerySet[Membership]) -> None:
        updated = queryset.update(role=Membership.Role.LEAD)
        self.message_user(request, _("%(count)d member(s) updated.") % {"count": updated})

    @admin.action(description=_("Make selected members ordinary members"))
    def make_member(self, request: HttpRequest, queryset: QuerySet[Membership]) -> None:
        updated = queryset.update(role=Membership.Role.MEMBER)
        self.message_user(request, _("%(count)d member(s) updated.") % {"count": updated})


class UpcomingFilter(admin.SimpleListFilter):
    title = _("time")
    parameter_name = "time"

    def lookups(self, request: HttpRequest, model_admin: admin.ModelAdmin) -> tuple:
        return (("upcoming", _("Upcoming")), ("past", _("Past")))

    def queryset(self, request: HttpRequest, queryset: QuerySet[TeamMeeting]) -> QuerySet[TeamMeeting]:
        if self.value() == "upcoming":
            return queryset.filter(scheduled_at__gte=timezone.now())
        if self.value() == "past":
            return queryset.filter(scheduled_at__lt=timezone.now())
        return queryset


@admin.register(TeamMeeting)
class TeamMeetingAdmin(admin.ModelAdmin):
    list_display = ("title", "team", "scheduled_at", "created_by", "created_at")
    list_filter = (UpcomingFilter, "team__project", "scheduled_at")
    search_fields = ("title", "agenda", "team__name")
    list_select_related = ("team", "created_by")
    autocomplete_fields = ("team", "created_by")
    fieldsets = (
        (_("General information"), {"fields": ("id", "team", "title", "agenda")}),
        (_("Schedule"), {"fields": ("scheduled_at", "created_by")}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")
    date_hierarchy = "scheduled_at"

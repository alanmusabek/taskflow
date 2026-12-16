from typing import Optional

from django.contrib import admin
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils.translation import gettext_lazy as _

from .models import Milestone, Project, ProjectLink


class MilestoneInline(admin.TabularInline):
    model = Milestone
    extra = 0
    fields = ("title", "due_date", "is_completed")


class ProjectLinkInline(admin.TabularInline):
    model = ProjectLink
    extra = 0
    fields = ("title", "url")


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "owner",
        "status",
        "deadline",
        "tasks_count",
        "created_at",
    )
    list_display_links = ("name",)
    list_filter = ("status", "created_at", "deadline")
    search_fields = ("name", "description", "owner__email")
    list_select_related = ("owner",)
    ordering = ("-created_at",)
    readonly_fields = ("created_at", "updated_at")
    autocomplete_fields = ("owner",)
    inlines = (MilestoneInline, ProjectLinkInline)
    actions = ("make_active", "make_completed")
    fieldsets = (
        (_("General information"), {"fields": ("name", "description", "owner")}),
        (_("Progress"), {"fields": ("status", "deadline")}),
        (_("Date and time information"), {"fields": ("created_at", "updated_at")}),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[Project]:
        """tasks_count with one query for the whole page (no N+1)."""
        return super().get_queryset(request).annotate(tasks_total=Count("tasks"))

    @admin.display(description=_("tasks"), ordering="tasks_total")
    def tasks_count(self, obj: Project) -> int:
        return obj.tasks_total

    @admin.action(description=_("Mark selected projects as active"))
    def make_active(self, request: HttpRequest, queryset: QuerySet[Project]) -> None:
        updated = queryset.update(status=Project.Status.ACTIVE)
        self.message_user(request, _("%(count)d project(s) updated.") % {"count": updated})

    @admin.action(description=_("Mark selected projects as completed"))
    def make_completed(self, request: HttpRequest, queryset: QuerySet[Project]) -> None:
        updated = queryset.update(status=Project.Status.COMPLETED)
        self.message_user(request, _("%(count)d project(s) updated.") % {"count": updated})


@admin.register(Milestone)
class MilestoneAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "due_date", "is_completed", "created_at")
    list_filter = ("is_completed", "due_date")
    search_fields = ("title", "project__name")
    list_select_related = ("project",)
    list_editable = ("is_completed",)
    fieldsets = (
        (_("General information"), {"fields": ("id", "project", "title")}),
        (_("Progress"), {"fields": (("due_date", "is_completed"),)}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")
    actions = ("mark_completed",)

    @admin.action(description=_("Mark selected milestones as completed"))
    def mark_completed(self, request: HttpRequest, queryset: QuerySet[Milestone]) -> None:
        updated = queryset.update(is_completed=True)
        self.message_user(request, _("%(count)d milestone(s) updated.") % {"count": updated})


@admin.register(ProjectLink)
class ProjectLinkAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "url", "created_at")
    list_filter = ("created_at",)
    search_fields = ("title", "url", "project__name")
    list_select_related = ("project",)
    fieldsets = (
        (_("General information"), {"fields": ("id", "project", "title", "url")}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")

    def get_readonly_fields(
        self, request: HttpRequest, obj: Optional[ProjectLink] = None
    ) -> tuple[str, ...]:
        """The project of an existing link cannot be changed."""
        if obj is not None:
            return ("project",) + self.readonly_fields
        return self.readonly_fields

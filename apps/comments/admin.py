from django.contrib import admin
from django.db.models import Count, QuerySet
from django.http import HttpRequest
from django.utils.text import Truncator
from django.utils.translation import gettext_lazy as _

from .models import Comment, Mention, Reaction


class MentionInline(admin.TabularInline):
    model = Mention
    extra = 0
    raw_id_fields = ("user",)
    readonly_fields = ("created_at",)


class ReactionInline(admin.TabularInline):
    model = Reaction
    extra = 0
    raw_id_fields = ("user",)
    readonly_fields = ("created_at",)


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "task",
        "author",
        "short_content",
        "reactions_count",
        "created_at",
        "updated_at",
    )
    list_filter = ("created_at", "task__project")
    search_fields = ("content", "author__email", "task__title")
    raw_id_fields = ("task", "author")
    fieldsets = (
        (_("General information"), {"fields": ("id", "task", "author", "content")}),
        (
            _("Date and time information"),
            {"fields": ("created_at", "updated_at"), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at", "updated_at")
    list_select_related = ("task", "author")
    ordering = ("-created_at",)
    inlines = (MentionInline, ReactionInline)

    def get_queryset(self, request: HttpRequest) -> QuerySet[Comment]:
        """reactions_count with one query for the whole page (no N+1)."""
        return super().get_queryset(request).annotate(reactions_total=Count("reactions"))

    @admin.display(description=_("content"))
    def short_content(self, obj: Comment) -> str:
        return Truncator(obj.content).chars(60)

    @admin.display(description=_("reactions"), ordering="reactions_total")
    def reactions_count(self, obj: Comment) -> int:
        return obj.reactions_total


@admin.register(Mention)
class MentionAdmin(admin.ModelAdmin):
    list_display = ("id", "comment", "user", "created_at")
    list_filter = ("created_at",)
    raw_id_fields = ("comment", "user")
    fieldsets = (
        (_("General information"), {"fields": ("id", "comment", "user")}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")
    list_select_related = ("comment", "user")
    search_fields = ("user__email", "comment__content")


@admin.register(Reaction)
class ReactionAdmin(admin.ModelAdmin):
    list_display = ("id", "comment", "user", "kind", "created_at")
    list_filter = ("kind", "created_at")
    raw_id_fields = ("comment", "user")
    fieldsets = (
        (_("General information"), {"fields": ("id", "comment", "user", "kind")}),
        (
            _("Date and time information"),
            {"fields": ("created_at",), "classes": ("collapse",)},
        ),
    )
    readonly_fields = ("id", "created_at")
    list_select_related = ("comment", "user")
    search_fields = ("user__email",)

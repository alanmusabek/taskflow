from django.contrib.admin import ModelAdmin, display, register
from django.core.handlers.wsgi import WSGIRequest
from django.db.models import Count, QuerySet
from django.utils.translation import gettext_lazy

from apps.tasks.forms import TaskAdminForm
from apps.tasks.models import Label, Task, TimeEntry


@register(Task)
class TaskAdmin(ModelAdmin):
    """Task admin class configuration."""

    form = TaskAdminForm

    list_display = (
        "id",
        "title",
        "project",
        "assignee",
        "status",
        "priority",
        "due_date",
        "created_by",
    )
    list_display_links = (
        "id",
        "title",
    )
    list_filter = (
        "status",
        "priority",
        "project",
        "due_date",
    )
    search_fields = (
        "id",
        "title",
        "description",
    )
    list_per_page = 50
    list_select_related = (
        "project",
        "assignee",
        "created_by",
    )
    save_on_top = True
    filter_horizontal = ("labels",)
    fieldsets = (
        (
            gettext_lazy("General information"),
            {
                "fields": (
                    "id",
                    "title",
                    "description",
                    "project",
                    "created_by",
                )
            },
        ),
        (
            gettext_lazy("Progress"),
            {
                "fields": (
                    ("status", "priority"),
                    "assignee",
                    "due_date",
                    "labels",
                )
            },
        ),
        (
            gettext_lazy("Date and time information"),
            {
                "fields": (
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )
    readonly_fields = (
        "id",
        "created_at",
        "updated_at",
    )

    def get_readonly_fields(self, request: WSGIRequest, obj: Task | None = None) -> tuple[str, ...]:
        """The project and the creator of an existing task cannot be changed."""

        if obj:
            return (
                "project",
                "created_by",
            ) + self.readonly_fields
        return self.readonly_fields


@register(Label)
class LabelAdmin(ModelAdmin):
    """Label admin class configuration."""

    list_display = (
        "id",
        "name",
        "color",
        "project",
        "tasks_count",
    )
    list_display_links = (
        "id",
        "name",
    )
    list_filter = ("project",)
    search_fields = (
        "name",
        "project__name",
    )
    list_select_related = ("project",)
    fieldsets = (
        (
            gettext_lazy("General information"),
            {
                "fields": (
                    "id",
                    "name",
                    "color",
                    "project",
                )
            },
        ),
    )
    readonly_fields = ("id",)

    def get_queryset(self, request: WSGIRequest) -> QuerySet[Label]:
        """Counts the tasks of every label in the same query (no N+1)."""
        return super().get_queryset(request).annotate(tasks_total=Count("tasks"))

    @display(description=gettext_lazy("tasks"), ordering="tasks_total")
    def tasks_count(self, obj: Label) -> int:
        """Number of tasks with this label."""
        return obj.tasks_total


@register(TimeEntry)
class TimeEntryAdmin(ModelAdmin):
    """TimeEntry admin class configuration."""

    list_display = (
        "id",
        "task",
        "user",
        "minutes",
        "spent_on",
        "created_at",
    )
    list_display_links = (
        "id",
        "task",
    )
    list_filter = (
        "spent_on",
        "task__project",
    )
    search_fields = (
        "task__title",
        "user__email",
        "note",
    )
    list_select_related = (
        "task",
        "user",
    )
    raw_id_fields = (
        "task",
        "user",
    )
    date_hierarchy = "spent_on"
    fieldsets = (
        (
            gettext_lazy("General information"),
            {
                "fields": (
                    "id",
                    "task",
                    "user",
                )
            },
        ),
        (
            gettext_lazy("Time"),
            {
                "fields": (
                    ("minutes", "spent_on"),
                    "note",
                )
            },
        ),
        (
            gettext_lazy("Date and time information"),
            {
                "fields": ("created_at",),
                "classes": ("collapse",),
            },
        ),
    )
    readonly_fields = (
        "id",
        "created_at",
    )

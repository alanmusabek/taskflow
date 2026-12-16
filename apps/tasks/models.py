from typing import Any

from django.conf import settings
from django.core.exceptions import NON_FIELD_ERRORS, ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db.models import (
    CASCADE,
    CheckConstraint,
    Q,
    PROTECT,
    CharField,
    DateField,
    DateTimeField,
    ForeignKey,
    Index,
    ManyToManyField,
    Model,
    PositiveIntegerField,
    TextChoices,
    TextField,
    UniqueConstraint,
)
from django.utils import timezone as django_timezone
from django.utils.translation import gettext, gettext_lazy

from .access import is_project_participant


class TaskStatus(TextChoices):
    TODO = "to_do", gettext_lazy("To Do")
    IN_PROGRESS = "in_progress", gettext_lazy("In Progress")
    DONE = "done", gettext_lazy("Done")


class TaskPriority(TextChoices):
    LOW = "low", gettext_lazy("Low")
    MEDIUM = "medium", gettext_lazy("Medium")
    HIGH = "high", gettext_lazy("High")


class Task(Model):
    """Individual work item that belongs to exactly one project."""

    TITLE_MAX_LEN = 200
    STATUS_MAX_LEN = 20
    PRIORITY_MAX_LEN = 10

    title = CharField(
        max_length=TITLE_MAX_LEN,
        verbose_name=gettext_lazy("Title"),
        help_text=gettext_lazy("Short name of the task."),
    )
    description = TextField(
        blank=True,
        default="",
        verbose_name=gettext_lazy("Description"),
    )
    project = ForeignKey(
        to="projects.Project",
        on_delete=PROTECT,
        related_name="tasks",
        verbose_name=gettext_lazy("Project"),
    )
    assignee = ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=PROTECT,
        null=True,
        blank=True,
        related_name="assigned_tasks",
        verbose_name=gettext_lazy("Assignee"),
    )
    created_by = ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=PROTECT,
        related_name="created_tasks",
        verbose_name=gettext_lazy("Created by"),
    )
    status = CharField(
        max_length=STATUS_MAX_LEN,
        choices=TaskStatus,
        default=TaskStatus.TODO,
        verbose_name=gettext_lazy("Status"),
    )
    priority = CharField(
        max_length=PRIORITY_MAX_LEN,
        choices=TaskPriority,
        default=TaskPriority.MEDIUM,
        verbose_name=gettext_lazy("Priority"),
    )
    due_date = DateField(
        null=True,
        blank=True,
        verbose_name=gettext_lazy("Deadline"),
        help_text=gettext_lazy("Cannot be earlier than the creation date."),
    )
    labels = ManyToManyField(
        to="tasks.Label",
        blank=True,
        related_name="tasks",
        verbose_name=gettext_lazy("Labels"),
    )
    created_at = DateTimeField(auto_now_add=True, verbose_name=gettext_lazy("Created at"))
    updated_at = DateTimeField(auto_now=True, verbose_name=gettext_lazy("Updated at"))

    class Meta:
        db_table = "tasks"
        ordering = ("-created_at",)
        verbose_name = gettext_lazy("task")
        verbose_name_plural = gettext_lazy("tasks")
        get_latest_by = "created_at"
        indexes = [
            Index(fields=("project", "status"), name="task_project_status_idx"),
        ]

    def __str__(self) -> str:
        """How the object looks in the admin and in the shell."""
        return self.title

    @classmethod
    def from_db(cls, db: str | None, field_names: list[str], values: list[Any]) -> "Task":
        """Remember the stored values so clean() can tell what changed."""
        instance = super().from_db(db, field_names, values)
        instance._loaded_due_date = instance.__dict__.get("due_date")
        instance._loaded_assignee_id = instance.__dict__.get("assignee_id")
        return instance

    def clean(self) -> None:
        """Python-level validation (called in forms / full_clean()).

        Rules that depend on "today" or on current team membership are only
        enforced when the relevant field is new or changed, so old tasks stay
        editable (e.g. marking an overdue task as done, or editing a task whose
        assignee has since left the project).
        """

        errors: dict[str, str] = {}
        is_new = self.pk is None

        if self.title.strip() == "":
            errors["title"] = gettext("Title cannot be empty")

        due_date_changed = is_new or self.due_date != getattr(
            self, "_loaded_due_date", None
        )
        if self.due_date is not None and due_date_changed:
            creation_date = (
                django_timezone.localdate(self.created_at)
                if self.created_at is not None
                else django_timezone.localdate()
            )
            if self.due_date < creation_date:
                errors["due_date"] = gettext(
                    "Due date cannot be earlier than creation date."
                )

        if self.project_id is not None:
            assignee_changed = is_new or self.assignee_id != getattr(
                self, "_loaded_assignee_id", None
            )
            if (
                self.assignee_id is not None
                and assignee_changed
                and not is_project_participant(self.project, self.assignee_id)
            ):
                errors["assignee"] = gettext(
                    "Assignee must be the project owner or a member of "
                    "a team in this project."
                )

            # created_by is not a form field, so this error is reported as a
            # non-field error. Superusers may create tasks in any project.
            if (
                is_new
                and self.created_by_id is not None
                and not self.created_by.is_superuser
                and not is_project_participant(self.project, self.created_by_id)
            ):
                errors[NON_FIELD_ERRORS] = gettext(
                    "The creator must be the project owner or a member of "
                    "a team in this project."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Validate the task before saving it."""
        self.full_clean()
        super().save(*args, **kwargs)
        self._loaded_due_date = self.due_date
        self._loaded_assignee_id = self.assignee_id


class Label(Model):
    """Coloured tag of a project. A task can have many labels."""

    NAME_MAX_LEN = 50
    COLOR_MAX_LEN = 7

    name = CharField(max_length=NAME_MAX_LEN, verbose_name=gettext_lazy("Name"))
    color = CharField(
        max_length=COLOR_MAX_LEN,
        verbose_name=gettext_lazy("Colour"),
        default="#808080",
        validators=[RegexValidator(r"^#[0-9a-fA-F]{6}$")],
        help_text=gettext_lazy("HEX colour, for example #ff0000."),
    )
    project = ForeignKey(
        to="projects.Project",
        on_delete=CASCADE,
        related_name="labels",
        verbose_name=gettext_lazy("Project"),
    )

    class Meta:
        db_table = "task_labels"
        ordering = ("name",)
        verbose_name = gettext_lazy("label")
        verbose_name_plural = gettext_lazy("labels")
        constraints = [
            UniqueConstraint(fields=("project", "name"), name="unique_label_name_in_project"),
        ]

    def __str__(self) -> str:
        """How the object looks in the admin and in the shell."""
        return self.name


class TimeEntry(Model):
    """Time that a user spent on a task."""

    NOTE_MAX_LEN = 255

    task = ForeignKey(
        to=Task,
        on_delete=CASCADE,
        related_name="time_entries",
        verbose_name=gettext_lazy("Task"),
    )
    user = ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=PROTECT,
        related_name="time_entries",
        verbose_name=gettext_lazy("User"),
    )
    minutes = PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(24 * 60)],
        verbose_name=gettext_lazy("Minutes"),
    )
    note = CharField(max_length=NOTE_MAX_LEN, blank=True, default="", verbose_name=gettext_lazy("Note"))
    spent_on = DateField(default=django_timezone.localdate, verbose_name=gettext_lazy("Spent on"))
    created_at = DateTimeField(auto_now_add=True, verbose_name=gettext_lazy("Created at"))

    class Meta:
        db_table = "time_entries"
        ordering = ("-id",)
        verbose_name = gettext_lazy("time entry")
        verbose_name_plural = gettext_lazy("time entries")
        constraints = [
            CheckConstraint(
                condition=Q(minutes__gte=1) & Q(minutes__lte=24 * 60),
                name="time_entry_minutes_1_to_1440",
            ),
        ]

    def __str__(self) -> str:
        """How the object looks in the admin and in the shell."""
        return f"{self.minutes} min on {self.task}"

from typing import Any

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Project(models.Model):
    """A project of the user: it has teams, tasks, milestones and links."""

    NAME_MAX_LENGTH = 200
    STATUS_MAX_LENGTH = 10

    class Status(models.TextChoices):
        PLANNING = "Planning", _("Planning")
        ACTIVE = "Active", _("Active")
        COMPLETED = "Completed", _("Completed")
        CANCELLED = "Cancelled", _("Cancelled")

    name = models.CharField(_("name"), max_length=NAME_MAX_LENGTH)
    description = models.TextField(_("description"), blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="projects",
        verbose_name=_("owner"),
    )
    status = models.CharField(
        _("status"),
        max_length=STATUS_MAX_LENGTH,
        choices=Status.choices,
        default=Status.PLANNING,
    )
    deadline = models.DateField(
        _("deadline"),
        null=True,
        blank=True,
        help_text=_("Cannot be earlier than the creation date."),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    updated_at = models.DateTimeField(_("updated at"), auto_now=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("project")
        verbose_name_plural = _("projects")
        indexes = [
            models.Index(fields=("owner", "status"), name="project_owner_status_idx"),
        ]

    def clean(self) -> None:
        super().clean()
        creation_date = (
            timezone.localdate(self.created_at)
            if self.created_at is not None
            else timezone.localdate()
        )
        if self.deadline is not None and self.deadline < creation_date:
            raise ValidationError(
                {"deadline": _("Deadline cannot be earlier than creation date.")}
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Milestone(models.Model):
    """An important point of the project, for example "MVP"."""

    TITLE_MAX_LENGTH = 200

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="milestones",
        verbose_name=_("project"),
    )
    title = models.CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    due_date = models.DateField(_("due date"), null=True, blank=True)
    is_completed = models.BooleanField(_("completed"), default=False)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("due_date", "id")
        verbose_name = _("milestone")
        verbose_name_plural = _("milestones")
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(title=""),
                name="milestone_title_not_empty",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class ProjectLink(models.Model):
    """A useful link of the project: repository, design, documents."""

    TITLE_MAX_LENGTH = 100

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="links",
        verbose_name=_("project"),
    )
    title = models.CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    url = models.URLField(_("URL"))
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("project link")
        verbose_name_plural = _("project links")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "url"), name="unique_project_link_url"
            ),
        ]

    def __str__(self) -> str:
        return self.title

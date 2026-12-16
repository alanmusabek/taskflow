from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class Team(models.Model):
    """A group of people inside one project."""

    NAME_MAX_LENGTH = 150

    name = models.CharField(_("name"), max_length=NAME_MAX_LENGTH)
    description = models.TextField(_("description"), blank=True)
    # related_query_name keeps the old lookups (project__team__..., team__membership__...)
    # that other apps already use, while related_name gives project.teams.all().
    project = models.ForeignKey(
        "projects.Project",
        on_delete=models.CASCADE,
        related_name="teams",
        related_query_name="team",
        verbose_name=_("project"),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("name",)
        verbose_name = _("team")
        verbose_name_plural = _("teams")
        constraints = [
            models.UniqueConstraint(
                fields=("project", "name"), name="unique_team_name_in_project"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class Membership(models.Model):
    """A user in a team, with a role."""

    ROLE_MAX_LENGTH = 10

    class Role(models.TextChoices):
        MEMBER = "member", _("Member")
        LEAD = "lead", _("Team lead")

    ROLE_MEMBER = Role.MEMBER
    ROLE_LEAD = Role.LEAD

    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name="memberships",
        related_query_name="membership",
        verbose_name=_("team"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
        related_query_name="membership",
        verbose_name=_("user"),
    )
    role = models.CharField(
        _("role"),
        max_length=ROLE_MAX_LENGTH,
        choices=Role.choices,
        default=Role.MEMBER,
    )
    joined_at = models.DateTimeField(_("joined at"), auto_now_add=True)

    class Meta:
        ordering = ("team", "id")
        verbose_name = _("membership")
        verbose_name_plural = _("memberships")
        constraints = [
            models.UniqueConstraint(fields=("team", "user"), name="unique_team_member"),
        ]

    def __str__(self) -> str:
        return f"{self.user} in {self.team}"


class TeamMeeting(models.Model):
    TITLE_MAX_LENGTH = 150

    team = models.ForeignKey(
        Team,
        on_delete=models.CASCADE,
        related_name="meetings",
        verbose_name=_("team"),
    )
    title = models.CharField(_("title"), max_length=TITLE_MAX_LENGTH)
    agenda = models.TextField(_("agenda"), blank=True)
    scheduled_at = models.DateTimeField(_("scheduled at"))
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="created_meetings",
        verbose_name=_("created by"),
    )
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        ordering = ("scheduled_at", "id")
        verbose_name = _("team meeting")
        verbose_name_plural = _("team meetings")
        indexes = [
            models.Index(fields=("team", "scheduled_at"), name="meeting_team_time_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(title=""), name="meeting_title_not_empty"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} - {self.team}"

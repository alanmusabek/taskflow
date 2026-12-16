from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.translation import gettext, gettext_lazy
from django.forms import DateInput, ModelForm, Textarea, TextInput

from apps.projects.models import Project
from apps.tasks.models import Task


class TaskAdminForm(ModelForm):
    """Task form for the admin panel."""

    class Meta:
        model = Task
        fields = "__all__"
        widgets = {
            "title": TextInput(attrs={"placeholder": gettext_lazy("e.g. Implement Authentication")}),
            "description": Textarea(attrs={"rows": 3}),
        }
        labels = {
            "due_date": gettext_lazy("Deadline"),
        }

    def clean_title(self) -> str:
        """Check one field: the title."""
        title: str = self.cleaned_data["title"]
        if len(title) < 3:
            raise ValidationError(gettext("Title must have at least 3 characters."))
        return title

    def clean(self) -> dict[str, Any]:
        """Check several fields together."""
        cleaned_data: dict[str, Any] = super().clean()
        if cleaned_data.get("status") == "done" and not cleaned_data.get("assignee"):
            self.add_error("assignee", gettext("A finished task must have an assignee."))

        project = cleaned_data.get("project")
        project_id = project.id if project else self.instance.project_id
        for label in cleaned_data.get("labels", []):
            if label.project_id != project_id:
                self.add_error(
                    "labels",
                    gettext("Label '%(name)s' belongs to another project.")
                    % {"name": label.name},
                )
        return cleaned_data


class TaskForm(ModelForm):
    """Task form for regular users (create / edit inside a project)."""

    def __init__(self, *args: Any, project: Project | None = None, **kwargs: Any) -> None:
        """Only participants of the project can be chosen as the assignee."""
        super().__init__(*args, **kwargs)

        if project is not None:
            # Same rule as Task.clean(): owner or member of a project team.
            self.fields["assignee"].queryset = (
                get_user_model()
                .objects.filter(
                    Q(pk=project.owner_id)
                    | Q(membership__team__project=project)
                )
                .distinct()
            )

    class Meta:
        model = Task
        fields = ("title", "description", "assignee", "status", "priority", "due_date")
        widgets = {
            "title": TextInput(attrs={"class": "form-control"}),
            "description": Textarea(attrs={"class": "form-control", "rows": 4}),
            "due_date": DateInput(attrs={"class": "form-control", "type": "date"}),
        }

from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext

from rest_framework.serializers import (
    ChoiceField,
    IntegerField,
    ModelSerializer,
    Serializer,
    ValidationError,
)

from apps.abstracts.decorators import MAX_OBJECT_ID
from apps.accounts.serializers import UserShortSerializer
from apps.projects.models import Project
from apps.tasks.access import can_access_project
from apps.tasks.models import Label, Task, TaskPriority, TaskStatus, TimeEntry


class ProjectShortSerializer(ModelSerializer):
    """The project inside a task: id and name, not only the id."""

    class Meta:
        model = Project
        fields = ("id", "name")
        read_only_fields = fields


class LabelShortSerializer(ModelSerializer):
    """A label inside a task."""

    class Meta:
        model = Label
        fields = ("id", "name", "color")
        read_only_fields = fields


# ----------------------------------------------
# Task
#
class TaskBaseSerializer(ModelSerializer):
    """Base serializer for Task model."""

    class Meta:
        """
        Meta data of the Serializer.
        """

        model = Task
        fields = "__all__"

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Labels must belong to the project of the task."""
        project = attrs.get("project") or getattr(self.instance, "project", None)
        for label in attrs.get("labels", []):
            if label.project_id != project.id:
                raise ValidationError(
                    {
                        "labels": [
                            gettext("Label '%(name)s' belongs to another project.")
                            % {"name": label.name}
                        ]
                    }
                )
        return attrs

    def create(self, validated_data: dict[str, Any]) -> Task:
        """Creates the task. The creator is the user of the request."""
        validated_data["created_by"] = self.context["request"].user
        try:
            return super().create(validated_data)
        except DjangoValidationError as error:
            raise ValidationError(error.message_dict)

    def update(self, instance: Task, validated_data: dict[str, Any]) -> Task:
        """Updates the task. Task.clean() errors become 400 answers."""
        try:
            return super().update(instance, validated_data)
        except DjangoValidationError as error:
            raise ValidationError(error.message_dict)


class TaskQuerySerializer(Serializer):
    """Filters of the task list: ?project=1&status=done&priority=high"""

    project = IntegerField(required=False, min_value=1, max_value=MAX_OBJECT_ID)
    status = ChoiceField(choices=TaskStatus.choices, required=False)
    priority = ChoiceField(choices=TaskPriority.choices, required=False)


class TaskListSerializer(TaskBaseSerializer):
    """
    Serializer for listing Task instances.
    The project, the assignee and the labels are objects, comments_count comes from annotate().
    """

    project = ProjectShortSerializer(read_only=True)
    assignee = UserShortSerializer(read_only=True)
    labels = LabelShortSerializer(many=True, read_only=True)
    comments_count = IntegerField(read_only=True)

    class Meta(TaskBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "id",
            "title",
            "project",
            "assignee",
            "status",
            "priority",
            "due_date",
            "labels",
            "comments_count",
        )


class TaskDetailSerializer(TaskBaseSerializer):
    """
    Serializer for displaying detail Task instances.
    The project, the users and the labels are objects inside the task.
    """

    project = ProjectShortSerializer(read_only=True)
    assignee = UserShortSerializer(read_only=True)
    created_by = UserShortSerializer(read_only=True)
    labels = LabelShortSerializer(many=True, read_only=True)

    class Meta(TaskBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "id",
            "title",
            "description",
            "project",
            "assignee",
            "created_by",
            "status",
            "priority",
            "due_date",
            "labels",
            "created_at",
            "updated_at",
        )


class TaskCreateSerializer(TaskBaseSerializer):
    """Serializer for creating Task instances."""

    class Meta(TaskBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "title",
            "description",
            "project",
            "assignee",
            "status",
            "priority",
            "due_date",
            "labels",
        )


class TaskUpdateSerializer(TaskBaseSerializer):
    """Serializer for updating Task instances (the project can't be changed)."""

    class Meta(TaskBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "title",
            "description",
            "assignee",
            "status",
            "priority",
            "due_date",
            "labels",
        )


class TaskStatusSerializer(Serializer):
    """Serializer for the change of a task status."""

    status = ChoiceField(choices=TaskStatus.choices, required=True)

    class Meta:
        """Customization of the Serializer metadata."""

        fields = ("status",)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """A PATCH request is checked as partial, so "required" alone doesn't stop an empty body."""
        if "status" not in attrs:
            raise ValidationError({"status": [gettext("Send the new status.")]})
        return attrs


# ----------------------------------------------
# Label
#
class LabelQuerySerializer(Serializer):
    """Filter of the label list: ?project=1"""

    project = IntegerField(required=False, min_value=1, max_value=MAX_OBJECT_ID)


class LabelBaseSerializer(ModelSerializer):
    """Base serializer for Label model."""

    class Meta:
        """
        Meta data of the Serializer.
        """

        model = Label
        fields = "__all__"


class LabelListSerializer(LabelBaseSerializer):
    """Serializer for listing Label instances."""

    class Meta(LabelBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "id",
            "name",
            "color",
            "project",
        )


class LabelCreateSerializer(LabelBaseSerializer):
    """Serializer for creating Label instances."""

    class Meta(LabelBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "name",
            "color",
            "project",
        )

    def validate_project(self, value: Project) -> Project:
        """Only the project owner (or a superuser) can add labels to it,
        the same rule as for changing and deleting labels."""
        user = self.context["request"].user
        if not (user.is_superuser or value.owner_id == user.id):
            raise ValidationError(gettext("Only the project owner can add labels."))
        return value


class LabelUpdateSerializer(LabelBaseSerializer):
    """Serializer for updating Label instances."""

    class Meta(LabelBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "name",
            "color",
        )

    def validate_name(self, value: str) -> str:
        """Two labels of one project can't have the same name."""
        label: Label = self.instance
        same_name = Label.objects.filter(project_id=label.project_id, name=value).exclude(id=label.id)
        if same_name.exists():
            raise ValidationError(gettext("The project already has a label with this name."))
        return value


# ----------------------------------------------
# TimeEntry
#
class TimeEntryQuerySerializer(Serializer):
    """Filter of the time entry list: ?task=1"""

    task = IntegerField(required=False, min_value=1, max_value=MAX_OBJECT_ID)


class TimeEntryBaseSerializer(ModelSerializer):
    """Base serializer for TimeEntry model."""

    class Meta:
        """
        Meta data of the Serializer.
        """

        model = TimeEntry
        fields = "__all__"


class TimeEntryListSerializer(TimeEntryBaseSerializer):
    """Serializer for listing TimeEntry instances."""

    class Meta(TimeEntryBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "id",
            "task",
            "user",
            "minutes",
            "spent_on",
        )


class TimeEntryDetailSerializer(TimeEntryBaseSerializer):
    """Serializer for displaying detail TimeEntry instances."""

    class Meta(TimeEntryBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "id",
            "task",
            "user",
            "minutes",
            "note",
            "spent_on",
            "created_at",
        )


class TimeEntryCreateSerializer(TimeEntryBaseSerializer):
    """Serializer for creating TimeEntry instances."""

    class Meta(TimeEntryBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "task",
            "minutes",
            "note",
            "spent_on",
        )

    def validate_task(self, value: Task) -> Task:
        """Only a participant of the project can log time on its tasks."""
        if not can_access_project(self.context["request"].user, value.project):
            raise ValidationError(gettext("You have no access to this task."))
        return value

    def create(self, validated_data: dict[str, Any]) -> TimeEntry:
        """Creates the entry. The author is the user of the request."""
        validated_data["user"] = self.context["request"].user
        return super().create(validated_data)


class TimeEntryUpdateSerializer(TimeEntryBaseSerializer):
    """Serializer for updating TimeEntry instances."""

    class Meta(TimeEntryBaseSerializer.Meta):
        """
        Meta data of the Serializer.
        """

        fields = (
            "minutes",
            "note",
            "spent_on",
        )

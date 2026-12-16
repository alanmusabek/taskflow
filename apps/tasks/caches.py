from typing import Any, Optional

from django.contrib.auth import get_user_model
from django.core.cache import cache

from apps.projects.models import Project
from apps.teams.models import Membership


class TaskStatsCacheAccessor:
    """Gets, sets and deletes the task statistics of a user in the cache."""

    KEY_PREFIX = "tasks:stats"
    TIMEOUT = 60 * 5  # 5 minutes

    @classmethod
    def make_key(cls, user_id: int | str) -> str:
        """tasks:stats:<user_id>"""
        return f"{cls.KEY_PREFIX}:{user_id}"

    @classmethod
    def get(cls, user_id: int | str) -> Optional[dict[str, Any]]:
        """The saved stats of the user, or None if there are none."""
        return cache.get(cls.make_key(user_id))

    @classmethod
    def set(cls, user_id: int | str, data: dict[str, Any]) -> None:
        """Saves the stats of the user for TIMEOUT seconds."""
        cache.set(cls.make_key(user_id), data, timeout=cls.TIMEOUT)

    @classmethod
    def delete_for_project(cls, project: Project) -> None:
        """Stats of everyone who sees this project: owner, team members, superusers."""
        user_ids: set[int] = {project.owner_id}
        user_ids.update(
            Membership.objects.filter(team__project=project).values_list("user_id", flat=True)
        )
        user_ids.update(
            get_user_model().objects.filter(is_superuser=True).values_list("id", flat=True)
        )
        for user_id in user_ids:
            cache.delete(cls.make_key(user_id))

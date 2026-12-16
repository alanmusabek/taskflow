from typing import Any

from django import template

from apps.comments.access import can_access_task, can_modify_comment
from apps.tasks.models import Task

register = template.Library()


@register.inclusion_tag("comments/_task_comments.html", takes_context=True)
def task_comments(context: dict[str, Any], task: Task) -> dict[str, Any]:
    """Comments of a task to embed into the task detail page.

    The block reads and writes comments through the REST API
    (/api/comments/), so the page itself needs no comment views.

    Usage in a template:
        {% load comments_tags %}
        {% task_comments task %}
    """
    user = context["request"].user

    if not can_access_task(user, task):
        return {"allowed": False}

    comments = []
    for comment in task.comments.select_related("author"):
        comment.user_can_modify = can_modify_comment(user, comment)
        comments.append(comment)

    return {
        "allowed": True,
        "task": task,
        "comments": comments,
    }

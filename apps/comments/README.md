# Comments app

Discussion under a task: comments, @mentions and reactions.
Everything is available through a REST API under `/api/comments/v1/`
(JWT or session authentication, like the rest of the project).

## Models

| Model | Fields | Notes |
|---|---|---|
| `Comment` | `task`, `author`, `content`, `created_at`, `updated_at` | text is stripped and cannot be empty; deleting a task deletes its comments; a user with comments cannot be deleted (`PROTECT`) |
| `Mention` | `comment`, `user`, `created_at` | unique per `(comment, user)`; created automatically from `@email` in the text |
| `Reaction` | `comment`, `user`, `kind`, `created_at` | `kind`: `like`, `love`, `laugh`, `sad`; unique per `(comment, user, kind)` |

## Endpoints

| Method and URL | What it does |
|---|---|
| `POST /api/comments/v1/comments` | create a comment: `{"task": 1, "content": "text"}` (20 per minute per user) |
| `GET /api/comments/v1/comments` | list; filters `?task=`, `?author=`, search `?search=` |
| `GET /api/comments/v1/comments/{id}` | one comment |
| `PATCH /api/comments/v1/comments/{id}` | edit the text (author or project admin) |
| `DELETE /api/comments/v1/comments/{id}` | delete (author or project admin) |
| `POST /api/comments/v1/comments/{id}/react` | `{"kind": "like"}` sets the reaction, the same request again removes it (30 per minute per user) |
| `GET /api/comments/v1/comments/{id}/reactions` | counters per kind, e.g. `{"like": 2, "love": 0, ...}` (cached) |
| `GET /api/comments/v1/comments/count?task=1` | number of comments of a task (cached) |
| `GET /api/comments/v1/comments/my-mentions` | comments where I am @mentioned |

The author and the task are objects inside a comment (not only ids).
Live event (Redis Pub/Sub, `python manage.py listenevents`): `comment.created`.
Postman: `docs/taskflow-comments.postman_collection.json`.

`PUT` is not allowed. Too many requests get `429` with a `Retry-After` header.

### Mentions

Users log in with e-mail, so a mention is written as `@name@example.com`.
Only active users are mentioned. Mentions are recalculated when a comment is
edited; only newly mentioned users get a notification.

## Who can do what

* **Read, create, react** – owner of the project, members of its teams, superusers.
* **Edit, delete** – the comment author, the project owner, staff, superusers.
* Everybody else gets `404` for existing comments (they are hidden) and `403`
  when creating a comment on a task of a foreign project.

The rules live in `access.py`; `permissions.py` wraps them in DRF permission classes
(`IsTaskParticipant`, `IsAuthorOrProjectAdmin`).

## Redis cache

Default cache (`CACHES`), TTL 5 minutes. Keys are reset by signals (`signals.py`)
when a comment or a reaction is created or deleted.

| Key | Value |
|---|---|
| `comments:task:{task_id}:count` | number of comments of the task |
| `comments:comment:{comment_id}:reactions` | `{kind: count}` |

`queryset.update()` and `queryset.delete()` on `Reaction` do send signals, but raw
`bulk_create` and `update()` do not: reset the key by hand in that case.

## Celery tasks (`tasks.py`)

| Task | Type | What it does |
|---|---|---|
| `notify_mentioned_users(comment_id, user_ids)` | on demand | notification for each newly mentioned user (not for the author) |
| `notify_task_assignee(comment_id)` | on demand | notification for the task assignee about a new comment (not if they wrote it) |
| `send_daily_comment_digest()` | periodic, every day at 08:00 UTC (`CELERY_BEAT_SCHEDULE`) | one notification per assignee with the number of new comments of the last 24 hours |

On-demand tasks are started with `transaction.on_commit`, so they never see a
comment that is not saved yet. Notifications are created with `notify()` from
`apps.accounts.services`.

Run locally (Redis must be running):

```bash
celery -A settings worker -l info          # on Windows add: --pool=solo
celery -A settings beat -l info
```

## Task page

`{% task_comments task %}` (`templatetags/comments_tags.py`) still embeds the comments
block into the task detail page. The block now calls the REST API with `fetch`
instead of the old HTML views.

## Translations

English (default), Russian and Kazakh. Catalogs: `locale/ru` and `locale/kk`
(`django.po` and compiled `django.mo`). The language of a request is chosen by
`UserLanguageMiddleware` (`?lang=`, user's `preferred_language`, `Accept-Language`).

* API errors (serializers, permissions) use `gettext_lazy`, so they follow the request language.
* Celery notifications are written in the language of the **recipient**
  (`translation.override(user.preferred_language)`), not of the author.
* The digest uses `ngettext`: Russian has separate forms for 1, 2–4 and 5+ comments.

After adding a new `_("...")` string run `python manage.py makemessages -l ru -l kk`
from inside `apps/comments`, translate it in the two `.po` files and run
`python manage.py compilemessages --ignore=.venv`.

## Tests

```bash
python manage.py test apps.comments --settings=settings.config.test
```

The test settings use an in-memory cache and eager Celery, so Redis is not needed.

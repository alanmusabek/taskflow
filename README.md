# TaskFlow

Project management API: projects, teams, tasks, comments.
Django 6.1, DRF, JWT, Redis (cache, rate limit, Pub/Sub), Celery, i18n (en / ru / kk).

## Run locally (Windows)

```powershell
.venv\Scripts\Activate.ps1
pip install -r requirements\dev.txt
copy .env.example .env        # TASKFLOW_ENV_ID=local
docker start taskflow-redis   # first time: docker run -d --name taskflow-redis -p 6379:6379 redis:7
python manage.py migrate
python manage.py seed         # test data for all 15 models
python manage.py compilemessages --ignore=.venv
python manage.py runserver
```

In more terminals:

```powershell
celery -A settings worker -l info --pool=solo
celery -A settings beat -l info
python manage.py listenevents   # live events from Redis Pub/Sub
```

Tests: `python manage.py test --settings=settings.env.test`

### Settings

```
settings/
  conf.py         values from .env + DRF, JWT, Redis, Celery settings
  base.py         Django settings that are the same everywhere
  environment.py  picks settings/env/<TASKFLOW_ENV_ID>.py
  env/local.py    DEBUG=True, SQLite
  env/prod.py     DEBUG=False, ALLOWED_HOSTS from .env, PostgreSQL
  env/test.py     LocMemCache, Celery runs tasks at once, no Pub/Sub
```

`manage.py`, `wsgi.py`, `asgi.py` and `celery.py` read `TASKFLOW_ENV_ID` from `.env`.

### Test data: `python manage.py seed`

| Option | Default | Meaning |
|---|---|---|
| `--users N` | 20 | ordinary users (+ one staff admin) |
| `--projects N` | 5 | projects, each with teams, members, meetings, milestones, links, labels |
| `--tasks N` | 8 | tasks per project, with labels, time entries, comments, mentions, reactions |
| `--clear` | - | delete the old seed data first (only `@seed.taskflow.local` users) |
| `--random-seed N` | - | the same data on every run |

Log in as `admin@seed.taskflow.local` or `user1@seed.taskflow.local`, password `SeedPass123!`.
Every table is filled with one `bulk_create`, the password is hashed once.

### Redis

| What | Where | Key / channel |
|---|---|---|
| Cache | DB 0 | `taskflow:...` |
| Rate limit counters | DB 0 | `ratelimit:<view>:<user or ip>:<window>` |
| One-time codes, JWT blacklist, language, unread counter | DB 0 | `accounts:...` |
| Pub/Sub events | DB 0 | channel `taskflow:events` |
| Celery broker / results | DB 1 / DB 2 | - |

## Shared tools (Accounts / Alan)

- Auth: `Authorization: Bearer <access token>` from `POST /api/accounts/v1/auth/login`.
  The old `/api/token/` is removed: it gave tokens to users with an unverified email.
- Rate limit (the only one in the project, counters in Redis):
  `from apps.common.ratelimit import rate_limit` then
  `@rate_limit(scope="user" | "ip" | "user_or_ip", rate="10/m")`.
  In lecture-style ViewSets the same limiter is `@throttle(rate="10/m")` from `apps.abstracts.decorators`.
- Pagination: `CustomPageNumberPagination` is the default (`?page=2&page_size=20`, max 100).
- Object lookup: `@find_queryset_object_by_query_pk(queryset=..., entity_name="Task")`.
  `queryset` can be a function `(view, request) -> QuerySet` to show only the user's objects.
  `abc` gives 400, an unknown or too big id gives 404, never 500.
- Pub/Sub: `from apps.common.pubsub import publish_event` then
  `publish_event("tasks.created", {"task": task.pk})`.
- Language: `request.user.preferred_language` (en, ru, kk). In Celery emails use
  `with translation.override(user.preferred_language): ...`
- Notifications: `from apps.accounts.services import notify` then `notify(user, "Title", "Message")`.

## Accounts API — /api/accounts/v1/

Models: `User`, `Profile`, `Notification`. No trailing slash.

| Method | URL | Description | Rate limit |
|---|---|---|---|
| POST | auth/register | `{email, first_name, last_name, preferred_language, password, password_confirm}`, emails a 6-digit code | 3/m ip |
| POST | auth/verify-email | `{email, code}` | 5/m ip |
| POST | auth/resend-code | `{email}` | 3/m ip |
| POST | auth/login | `{email, password}` -> `access`, `refresh`, `user`; also headers `X-Access-Token`, `X-Refresh-Token` | 5/m ip |
| POST | auth/token/refresh | `{refresh}` -> `access` (+ `X-Access-Token`) | 10/m ip |
| POST | auth/logout | `{refresh}`, both tokens go to the Redis blacklist | 10/m user |
| POST | auth/password-reset | `{email}` | 3/m ip |
| POST | auth/password-reset/confirm | `{email, code, new_password}` | 5/m ip |
| GET | users | `?is_active=&is_email_verified=&preferred_language=&search=`; staff: all, user: self | - |
| GET / PATCH | users/me | current user with nested `profile`, `projects_count`, `unread_notifications_count` | 20/m user (PATCH) |
| GET / PATCH / DELETE | users/{id} | DELETE deactivates the account | 20/m user (PATCH) |
| GET / POST | profiles | `?search=`; one profile per user | 10/m user (POST) |
| GET | profiles/me | my profile | - |
| GET / PATCH / DELETE | profiles/{id} | | - |
| GET / POST | notifications | `?is_read=false`; only staff create | 20/m user (POST) |
| GET / PATCH / DELETE | notifications/{id} | PATCH changes only `is_read` | - |
| GET | notifications/unread-count | cached in Redis | - |
| POST | notifications/mark-all-read | | - |

Errors: 400 wrong data, 401 no token / wrong password, 403 not allowed or email not verified,
404 not found or another user's object, 405 method not allowed, 429 too many requests.

Celery: `send_otp_email`, `send_welcome_email` (on demand, by id / email),
`delete_unverified_users` (daily 03:00), `delete_old_read_notifications` (daily 03:30).

Pub/Sub events: `accounts.user_registered`, `accounts.email_verified`,
`accounts.user_deactivated`, `accounts.notification_created`.

Translations: English (default), Russian (`ru`), Kazakh (`kk`). The language comes from
`?lang=`, then the user's `preferred_language` (cached in Redis), then `Accept-Language`.

## Tasks API

Base URL: `/api/tasks/v1/`. Every endpoint needs a JWT access token:

```
Authorization: Bearer <access token>
```

Get the token from `POST /api/accounts/v1/auth/login` with `{"email": "...", "password": "..."}`.

Postman: `docs/taskflow-tasks.postman_collection.json`. Run `python manage.py seed` first, then run the folders from top to bottom.

### Endpoints

| Resource | Endpoint | Description |
|---|---|---|
| Tasks | `GET /tasks` | Tasks of your projects, paginated. Filters: `?project=`, `?status=`, `?priority=`, `?page=`, `?page_size=`. A wrong filter gives `400` |
| | `POST /tasks` | Create a task |
| | `GET /tasks/<id>` | One task |
| | `PUT`, `PATCH /tasks/<id>` | Update a task |
| | `DELETE /tasks/<id>` | Delete a task |
| | `GET /tasks/my` | Tasks assigned to you |
| | `PATCH /tasks/<id>/status` | Change only the status. Body: `{"status": "in_progress"}`. Limit: 10 requests per minute |
| | `GET /tasks/<id>/time-spent` | Total logged minutes and minutes per user |
| | `GET /tasks/stats` | Number of tasks per status and number of overdue tasks. Cached in Redis for 5 minutes. Limit: 30 requests per minute |
| Labels | `GET`, `POST /labels` | List (filter `?project=`) and create |
| | `GET`, `PUT`, `PATCH`, `DELETE /labels/<id>` | Read, update, delete |
| Time entries | `GET`, `POST /time-entries` | List (filter `?task=`, cursor pagination) and create |
| | `GET`, `PUT`, `PATCH`, `DELETE /time-entries/<id>` | Read, update, delete |

### Permissions

- **Tasks:** any participant of the project (owner or team member) can read. Only the creator, the assignee, the project owner or a superuser can change or delete. The assignee must be a participant of the project.
- **Labels:** participants can read and create. Only the project owner or a superuser can change or delete. A task can only use labels from its own project.
- **Time entries:** participants can read and create. Only the author, the project owner or a superuser can change or delete.
- Users see only objects from their own projects. Objects from other projects return `404`, as if they don't exist.

### Responses and errors

| Code | Meaning |
|---|---|
| `200`, `201`, `204` | OK, created, deleted |
| `400` | Wrong data (errors per field) or the ID is not a number |
| `401` | No token or a bad token |
| `403` | You see the object but can't change it |
| `404` | Object not found |
| `429` | Too many requests. Wait `Retry-After` seconds |

Example of `429`:

```json
{"detail": "Too many requests. Please try again later.", "retry_after": 41}
```

### What the answers look like

- `GET /tasks` and `GET /tasks/my`: `project`, `assignee` and `labels` are objects, not ids. `comments_count` is counted by the database (`annotate`). One page always takes 3 queries, whatever the page size.
- `GET /tasks/<id>`: the same plus `created_by`, `description`, `created_at`, `updated_at`.
- To create or change a task, send ids: `{"title": "...", "project": 1, "assignee": 2, "labels": [1, 5]}`.

### Pagination

- Tasks and labels use pages: `{"count", "next", "previous", "results"}`. Page size is 10 by default, 100 at most (`?page_size=`).
- Time entries use a cursor (newest first). Use the `next` and `previous` links from the answer.

### Translations

Error messages are in English by default. Send the `Accept-Language` header (`ru` or `kk`) to get Russian or Kazakh:

```bash
curl -X POST http://127.0.0.1:8000/api/tasks/v1/tasks \
     -H "Authorization: Bearer <token>" \
     -H "Content-Type: application/json" \
     -H "Accept-Language: kk" \
     -d '{"title": "Test", "project": 1, "assignee": 99}'
```

Translation files are in `apps/tasks/locale`. After changing a `.po` file, run `python manage.py compilemessages`.

### Background tasks (Celery)

| Task | Type | What it does |
|---|---|---|
| `send_task_assigned_email` | on demand | Emails the assignee when a task is created or reassigned. Retries up to 3 times if the email server fails |
| `send_overdue_tasks_digest` | every day at 09:00 (Astana) | Emails every user the list of their overdue tasks |

### Live events (Redis Pub/Sub)

`task.created` and `task.status_changed` go to the `taskflow:events` channel. Watch them with `python manage.py listenevents`.

## Projects API - /api/projects/v1/ (Projects / Sanat)

Models: `Project`, `Milestone`, `ProjectLink`.
The owner can change a project. Team members can only read it. Others get 404.
Lists return the owner as an object and `tasks_count` / `members_count` from `annotate()` (no N+1).

| Method | URL | Description | Rate limit |
|---|---|---|---|
| GET | projects | `?status=`, `?search=`, `?ordering=-deadline`, `?page=` | - |
| POST | projects | Create, I am the owner | 10/m |
| GET / PATCH / DELETE | projects/{id} | Detail with milestones and links / update / delete | - |
| GET | projects/{id}/stats | Task and milestone numbers (Redis cache, 5 min) | 30/m |
| GET | projects/{id}/report | Stats, overdue tasks, open milestones | 10/m |
| GET | projects/{id}/members | Owner and team members | - |
| POST | projects/{id}/change-status | `{status}`, emails all members | - |
| POST | projects/{id}/transfer-ownership | `{user}`, new owner must be a member | - |
| POST | projects/{id}/email-report | Sends a CSV report to your email (Celery) | 5/m |
| CRUD | milestones | `?project=`, `?is_completed=` | - |
| CRUD | project-links | `?project=`, one URL once per project | - |

Status flow: Planning -> Active -> Completed. Planning or Active -> Cancelled.
Cancelled -> Planning.

Celery: `send_deadline_reminders` (daily 09:00 Almaty time),
`notify_status_changed`, `email_project_report` (on demand).

Live events: `project.created`, `project.status_changed`.

Translations: English, Russian, Kazakh (`apps/projects/locale`).


Postman: `docs/taskflow-projects.postman_collection.json`.

Tests: `python manage.py test apps.projects --settings=settings.env.test`


## Teams API - /api/teams/v1/ (Teams / Yerdaulet)
Models: `Team`, `Membership` (role: member / lead), `TeamMeeting`.
Team members can read. The team lead and the project owner can change. Others get 404.
The rules are in one place: `apps/teams/services.py`.
| Method | URL | Description | Rate limit |
|---|---|---|---|
| GET | teams | `?project=`, `?search=`; `members_count`, `meetings_count` from `annotate()` | - |
| POST | teams | Create (project owner), I become the lead | 10/m |
| GET / PATCH / DELETE | teams/{id} | Detail with members inside / update / delete | - |
| GET / POST | teams/{id}/members | Members / add `{user, role}` | 20/m |
| PATCH / DELETE | teams/{id}/members/{member_id} | Change the role / remove | - |
| CRUD | meetings | `?team=`, `?upcoming=true`; the time must be in the future | 10/m |
Celery: `send_meeting_reminder` (on demand, `apply_async(eta=...)` one hour before the meeting;
an old reminder does nothing if the meeting was moved), `send_daily_meetings_digest`
(every day 08:00 Almaty time, `CELERY_BEAT_SCHEDULE`).
Live events: `team.created`, `team.member_added`, `team.meeting_created`.
Translations: English, Russian, Kazakh (`apps/teams/locale`).
Postman: `docs/taskflow-teams.postman_collection.json`.
Tests: `python manage.py test apps.teams --settings=settings.env.test`

## Comments API - /api/comments/v1/ (Comments / Temirlan)
Models: `Comment`, `Mention` (made automatically from `@email` in the text), `Reaction` (like / love / laugh / sad).
Participants of the task's project can read, write and react. Only the author or a project admin
can edit or delete a comment. Others get 404.
| Method | URL | Description | Rate limit |
|---|---|---|---|
| GET | comments | `?task=`, `?author=`, `?search=`; the author is an object | - |
| POST | comments | Create `{task, content}`; mentions are found in the text | 20/m |
| GET / PATCH / DELETE | comments/{id} | Detail / edit / delete | - |
| POST | comments/{id}/react | `{kind}`; the same kind a second time removes it | 30/m |
| GET | comments/{id}/reactions | Reaction counters, cached in Redis | - |
| GET | comments/count | `?task=`; number of comments of a task, cached in Redis | - |
| GET | comments/my-mentions | Comments where I am mentioned | - |
Celery: `notify_task_assignee` and `notify_mentioned_users` (on demand, after a new comment),
`send_daily_comment_digest` (every day 08:00 Almaty time, `CELERY_BEAT_SCHEDULE`).
Live events: `comment.created`.
Translations: English, Russian, Kazakh (`apps/comments/locale`).
Postman: `docs/taskflow-comments.postman_collection.json`.
Tests: `python manage.py test apps.comments --settings=settings.env.test`

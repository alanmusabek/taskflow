# TaskFlow

## Run locally (Windows)

```powershell
.venv\Scripts\Activate.ps1
pip install -r requirements\dev.txt
docker start taskflow-redis   # first time: docker run -d --name taskflow-redis -p 6379:6379 redis:7
python manage.py migrate
python manage.py compilemessages --ignore=.venv
python manage.py runserver
```

In two more terminals:

```powershell
celery -A settings worker -l info --pool=solo
celery -A settings beat -l info
```

Tests: `python manage.py test --settings=settings.config.test`

## Shared tools (Accounts / Alan)

- Rate limit: `from apps.common.ratelimit import rate_limit`
  then `@rate_limit(scope="user" | "ip" | "user_or_ip", rate="10/m")` (s, m or h).
- Language: `request.user.preferred_language` (en, ru, kk). In Celery emails use
  `with translation.override(user.preferred_language): ...`
- Notifications for users: `from apps.accounts.extras.services import notify`
  then `notify(user, "Title", "Message")`.
- Auth: `Authorization: Bearer <access token>` from `POST /api/accounts/login/`.

## Accounts API — /api/accounts/

Models: `User`, `Profile`, `Notification`.

| Method | URL | Description | Rate limit |
|---|---|---|---|
| POST | users/ | Register, sends a 6-digit code by email | 3/m ip |
| GET | users/, users/me/, users/{id}/ | Read | - |
| PATCH | users/{id}/ | Update name / preferred_language | 20/m user |
| DELETE | users/{id}/ | Deactivate account | - |
| POST | verify-email/ | `{email, code}` | 5/m ip |
| POST | resend-code/ | `{email}` | 3/m ip |
| POST | login/ | `{email, password}` -> access, refresh | 5/m ip |
| POST | token/refresh/ | `{refresh}` | 10/m ip |
| POST | logout/ | `{refresh}`, blacklists both tokens | 10/m user |
| POST | password/reset/ | `{email}` | 3/m ip |
| POST | password/reset/confirm/ | `{email, code, new_password}` | 5/m ip |
| CRUD | profiles/, profiles/me/ | One profile per user | 10/m user (create) |
| CRUD | notifications/ | Staff create; owner reads, marks read, deletes | 20/m user (create) |
| GET | notifications/unread-count/ | Unread number (cached in Redis) | - |
| POST | notifications/mark-all-read/ | Mark all as read | - |

Celery: `send_otp_email`, `send_welcome_email` (on demand),
`delete_unverified_users` (daily 03:00).

Translations: English (default), Russian (`ru`), Kazakh (`kk`). The language comes from
`?lang=`, then the user's `preferred_language` (cached in Redis), then `Accept-Language`.



## Tasks API

Base URL: `/api/tasks/v1/`. Every endpoint needs a JWT access token:

```
Authorization: JWT <access token>
```

Get the token from `POST /api/token/` with `{"email": "...", "password": "..."}`, and refresh it with `POST /api/token/refresh/`.

### Endpoints

| Resource | Endpoint | Description |
|---|---|---|
| Tasks | `GET /tasks` | Tasks of your projects, paginated. Filters: `?project=`, `?status=`, `?priority=`, `?page=`, `?page_size=` |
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
- Users see only objects from their own projects. Objects from other projects return `403` (or are missing from lists).

### Responses and errors

| Code | Meaning |
|---|---|
| `200`, `201`, `204` | OK, created, deleted |
| `400` | Wrong data (errors per field) or the ID is not a number |
| `401` | No token or a bad token |
| `403` | No permission for this object |
| `404` | Object not found |
| `429` | Too many requests. Wait `Retry-After` seconds |

Example of `429`:

```json
{"detail": "Too many requests. Please try again later.", "retry_after": 41}
```

### Pagination

- Tasks and labels use pages: `{"count", "next", "previous", "results"}`. Page size is 10 by default, 100 at most (`?page_size=`).
- Time entries use a cursor (newest first). Use the `next` and `previous` links from the answer.

### Translations

Error messages are in English by default. Send the `Accept-Language` header (`ru` or `kk`) to get Russian or Kazakh:

```bash
curl -X POST http://127.0.0.1:8000/api/tasks/v1/tasks \
     -H "Authorization: JWT <token>" \
     -H "Content-Type: application/json" \
     -H "Accept-Language: kk" \
     -d '{"title": "Test", "project": 1, "assignee": 99}'
```

Translation files are in `apps/tasks/locale`. After changing a `.po` file, run `python manage.py compilemessages`.

### Background tasks (Celery)

| Task | Type | What it does |
|---|---|---|
| `send_task_assigned_email` | on demand | Emails the assignee when a task is created or reassigned. Retries up to 3 times if the email server fails |
| `send_overdue_tasks_digest` |

## Projects API - /api/ (Projects / Sanat)

Models: `Project`, `Milestone`, `ProjectLink`
Owner can change a project. Team members can only read it.

| Method | URL | Description | Rate limit |
|---|---|---|---|
| CRUD | projects/ | Filter by status, search by name, order by deadline | 10/m (create) |
| GET | projects/{id}/stats/ | Task and milestone numbers (Redis cache, 5 min) | 30/m |
| GET | projects/{id}/report/ | Stats, overdue tasks, open milestones | 10/m |
| GET | projects/{id}/members/ | Owner and team members | - |
| POST | projects/{id}/change-status/ | `{status}`, emails all members | - |
| POST | projects/{id}/transfer-ownership/ | `{user}`, new owner must be a member | - |
| POST | projects/{id}/email-report/ | Sends a CSV report to your email | 5/m |
| CRUD | milestones/ | Filter by project, is_completed | - |
| CRUD | project-links/ | Filter by project, one URL per project | - |

Status flow: Planning -> Active -> Completed. Planning or Active -> Cancelled.
Cancelled -> Planning.

Celery: `send_deadline_reminders` (daily 09:00 Almaty time),
`notify_status_changed`, `email_project_report` (on demand).

Translations: English, Russian, Kazakh (`apps/projects/locale`).

Tests: `python manage.py test apps.projects --settings=settings.config.test`
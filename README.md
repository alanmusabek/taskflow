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

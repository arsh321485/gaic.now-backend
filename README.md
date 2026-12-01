# gaic-backend

API server for gaic.now — Django 5.2 + Django REST Framework on MongoDB Atlas
(via the official `django-mongodb-backend`).

## Setup

Requires Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # create .venv and install dependencies
```

Create a `.env` file in the project root:

```
DEBUG=True
SECRET_KEY=<random secret>
MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?appName=Cluster0
MONGODB_NAME=gaic

# Microsoft login (Azure App Registration) — optional
MICROSOFT_CLIENT_ID=
MICROSOFT_CLIENT_SECRET=
MICROSOFT_TENANT_ID=organizations
```

## Run

```bash
uv run python manage.py migrate
uv run python manage.py createsuperuser
uv run python manage.py runserver
```

## Endpoints

| Path | Description |
|---|---|
| `GET  /api/v1/health/` | API + database status (public) |
| `POST /api/v1/auth/register/` | Create account (public) |
| `POST /api/v1/auth/login/` | Get JWT `access` / `refresh` tokens |
| `POST /api/v1/auth/refresh/` | Refresh access token |
| `GET/PATCH /api/v1/auth/me/` | Current user (Bearer token) |
| `GET  /api/v1/auth/microsoft/login/?redirect_uri=` | Sign in / sign up with Microsoft (open in a popup) |
| `GET  /api/v1/auth/microsoft/callback/` | Microsoft redirects here; not called by the frontend |
| `/api/docs/` | Swagger UI |
| `/admin/` | Django admin |

## Sign in with Microsoft (Teams)

One button handles both sign-up and login: a new Microsoft user gets an account
on first sign-in. The gaic.now tab receives the same JWTs that `/auth/login/`
returns.

During sign-in the backend also makes sure the user's organization has a
**GAIC.now** team in Microsoft Teams (`apps/teams_bot/provisioning.py`): it is
created on the first sign-in from that organization (one team per Microsoft
tenant) with the channels GAIC Dashboard, GAIC Governance, GAIC Alerts and
GAIC Reports (missing ones are added on later sign-ins), and the popup then
opens the GAIC Dashboard channel. If the team
is still being provisioned, cannot be created, or the user is not a member, the
popup opens Teams' home page instead and login still succeeds.

**Azure setup:** App registrations → New registration → add a **Web** redirect URI
`http://localhost:8000/api/v1/auth/microsoft/callback/` (plus the production URL),
create a client secret, and put the IDs in `.env`. API permissions (Microsoft
Graph, delegated): `User.Read`, `Team.Create`, `Team.ReadBasic.All`,
`Channel.Create`, `Channel.ReadBasic.All`, then
**Grant admin consent** for the organization.

**Frontend:** the page's origin must be listed in `CORS_ALLOWED_ORIGINS`, and the
login URL must be opened in a popup/new tab (not the same tab).

```js
const API = "http://localhost:8000";

function signInWithMicrosoft() {
  const url = `${API}/api/v1/auth/microsoft/login/?redirect_uri=${encodeURIComponent(window.location.origin)}`;
  window.open(url, "microsoft-login", "width=520,height=680");
}

window.addEventListener("message", (event) => {
  if (event.origin !== new URL(API).origin) return;   // only trust our backend
  const data = event.data;
  if (data?.type !== "MICROSOFT_LOGIN") return;

  if (data.success) {
    localStorage.setItem("access", data.tokens.access);
    localStorage.setItem("refresh", data.tokens.refresh);
    // data.user, data.is_new_user, data.teams_url and data.teams_team
    // ({status, team_id, team_name}) are also available.
    // The popup tab now opens Microsoft Teams by itself.
  } else {
    alert(data.error);  // popup closes itself after a few seconds
  }
});
```

Accounts that already exist with email/password are not linked automatically;
those users get an error and should keep signing in with their password.

## Project layout

```
config/            settings, urls, Mongo-specific contrib app configs
apps/core/         shared utilities, health check
apps/users/        custom User model, auth endpoints
apps/teams_bot/    Microsoft Teams: GAIC.now team + channels per organization (later: bot, cards)
mongo_migrations/  migrations for Django contrib apps (ObjectId primary keys)
tests/
```

New apps go under `apps/` and must be added to `INSTALLED_APPS`. Primary keys are
MongoDB `ObjectId`s, so expose them in serializers as strings.

## Development

```bash
uv run pytest                # tests (creates a temporary test_<db> database)
uv run ruff check --fix .    # lint
uv run ruff format .         # format
uv run pre-commit install    # run ruff on every commit
```

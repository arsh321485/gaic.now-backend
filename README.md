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
| `GET  /api/v1/teams/app/` | Teams app id + install link for "Add to Microsoft Teams" (public) |
| `POST /api/v1/teams/bot/messages/` | Teams bot endpoint; called only by Microsoft Bot Framework |
| `/api/docs/` | Swagger UI |
| `/admin/` | Django admin |

## Sign in with Microsoft (Teams)

One button handles both sign-up and login: a new Microsoft user gets an account
on first sign-in. The gaic.now tab receives the same JWTs that `/auth/login/`
returns.

Sign-in asks only for `User.Read` and `email`, which users approve themselves,
so it never needs an organization's admin.

**Automatic Teams setup.** If the user's organization has no GAIC.now team yet,
the popup continues to `/api/v1/auth/microsoft/teams-setup/`, which asks Microsoft
separately for `Team.Create`, `Team.ReadBasic.All` and `Channel.ReadBasic.All`
(consented once) and creates a private **GAIC.now** team with the GAIC Dashboard,
GAIC Governance, GAIC Alerts and GAIC Reports channels (`apps/teams_bot/setup.py`),
then opens GAIC Dashboard. If an organization requires an admin for this, only the
setup step stops; the user is already signed in. Once the team exists, later
sign-ins open GAIC Dashboard directly.

**Azure setup:** App registrations → New registration (supported account types:
any organizational directory) → add a **Web** redirect URI
`http://localhost:8000/api/v1/auth/microsoft/callback/` (plus the production URL),
create a client secret, and put the IDs in `.env` (`MICROSOFT_TENANT_ID=organizations`).
API permissions (Microsoft Graph, delegated): `User.Read`, `email`, `openid`,
`profile`, `offline_access`, plus `Team.Create`, `Team.ReadBasic.All`,
`Channel.ReadBasic.All` for Teams setup; none needs admin consent by default.
Do not add `Channel.Create` (admin consent required).

## Microsoft Teams app (`apps/teams_bot`)

When someone adds the gaic.now Teams app to a team, the bot creates the channels
GAIC Dashboard, GAIC Governance, GAIC Alerts and GAIC Reports and posts a welcome
card in GAIC Dashboard. The app uses RSC (resource-specific consent) permissions,
granted for that one team by the team's owner while adding the app, so no tenant
admin is involved (unless an organization's policy blocks third-party apps).

Setup:
1. **Azure Bot** resource (Azure portal → Create → Azure Bot): type *Single Tenant*,
   *Use existing app registration* with `MICROSOFT_CLIENT_ID` / the home tenant id.
   Configuration → Messaging endpoint:
   `https://gaic-now-backend.onrender.com/api/v1/teams/bot/messages/`.
   Channels → add **Microsoft Teams**.
2. `.env` / Render: `MICROSOFT_BOT_TENANT_ID=<home tenant id>`.
3. Build the app package and upload it to Teams (Apps → Manage your apps →
   Upload an app; or Teams admin center → Manage apps; later Partner Center for
   the Teams Store):

   ```bash
   uv run python manage.py build_teams_app --app-version 1.0.0   # -> dist/gaic-now-teams-app.zip
   ```

   Replace the placeholder icons in `apps/teams_bot/teams_app/` with the real
   logo (color.png 192×192, outline.png 32×32 white on transparent), and bump
   `--app-version` for every new upload.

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
apps/teams_bot/    Microsoft Teams app + bot: GAIC channels via RSC on install (later: cards)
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

### Faster tests on a local MongoDB

On Atlas the suite takes about 40 minutes (every query crosses the internet); on a
local MongoDB it takes about 1–2 minutes. Start a MongoDB just for tests (no admin
rights needed; a small cache and no diagnostic data keep it light), then point the
tests at it. `MONGODB_URI` set in the shell wins over `.env`, so nothing else changes.

```powershell
# once per boot, in its own terminal
& "C:\Program Files\MongoDB\Server\8.0\bin\mongod.exe" --dbpath "$env:LOCALAPPDATA\gaic-test-mongo\data" `
  --port 27018 --bind_ip 127.0.0.1 --wiredTigerCacheSizeGB 0.25 `
  --setParameter diagnosticDataCollectionEnabled=false

# run the tests against it
$env:MONGODB_URI = "mongodb://127.0.0.1:27018"; uv run pytest --create-db
```

Create the data folder first (`mkdir $env:LOCALAPPDATA\gaic-test-mongo\data`). Run
the suite on Atlas too before a release that changes how data is stored.

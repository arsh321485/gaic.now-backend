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
ALLOWED_HOSTS=localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=http://localhost:3000,http://localhost:5173
MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net/?appName=Cluster0
MONGODB_NAME=gaic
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
| `/api/docs/` | Swagger UI |
| `/admin/` | Django admin |

## Project layout

```
config/            settings, urls, Mongo-specific contrib app configs
apps/core/         shared utilities, health check
apps/users/        custom User model, auth endpoints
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

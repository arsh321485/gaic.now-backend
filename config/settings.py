"""
Django settings for the iso42001ready backend.

All environment-specific values are read from `.env` (see `.env.example`).
"""

from datetime import timedelta
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    MONGODB_NAME=(str, "gaic"),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
# Hostnames this backend is served on (no scheme, no port). Add production
# and test domains here when they are known.
ALLOWED_HOSTS = [
    "localhost",
    "127.0.0.1",
    "gaic-now-backend.onrender.com",
]

# Render terminates HTTPS at its proxy and forwards plain HTTP; trust its header
# so Django sees requests as https (correct absolute URLs, e.g. the Microsoft
# login callback, and working admin/CSRF checks).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")


# Application definition

INSTALLED_APPS = [
    "config.apps.MongoAdminConfig",
    "config.apps.MongoAuthConfig",
    "config.apps.MongoContentTypesConfig",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_mongodb_backend",
    # Third party
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    # Local
    "apps.core",
    "apps.users",
    "apps.teams_bot",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


# Database (MongoDB Atlas)

DATABASES = {
    "default": {
        "ENGINE": "django_mongodb_backend",
        "HOST": env("MONGODB_URI"),
        "NAME": env("MONGODB_NAME"),
    },
}

DATABASE_ROUTERS = ["django_mongodb_backend.routers.MongoRouter"]

DEFAULT_AUTO_FIELD = "django_mongodb_backend.fields.ObjectIdAutoField"

MIGRATION_MODULES = {
    "admin": "mongo_migrations.admin",
    "auth": "mongo_migrations.auth",
    "contenttypes": "mongo_migrations.contenttypes",
}


# Auth

AUTH_USER_MODEL = "users.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# Django REST Framework

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "iso42001ready API",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# Frontend sites (scheme + host + port) allowed to call this API. The same list
# decides where Microsoft login may send tokens, so only add our own frontends
# here, never third-party sites (Microsoft, Slack, ...).
CORS_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "https://gaic-now-frontend-mu.vercel.app",
]


# Microsoft (Entra ID / Teams) login. Frontend redirect_uri must be one of
# CORS_ALLOWED_ORIGINS. TENANT_ID: a tenant GUID (one organization only),
# "organizations" (any work/school account) or "common" (also personal accounts).

MICROSOFT_CLIENT_ID = env("MICROSOFT_CLIENT_ID", default="")
MICROSOFT_CLIENT_SECRET = env("MICROSOFT_CLIENT_SECRET", default="")
MICROSOFT_TENANT_ID = env("MICROSOFT_TENANT_ID", default="organizations")
# Optional: defaults to <this server>/api/v1/auth/microsoft/callback/
MICROSOFT_REDIRECT_URI = env("MICROSOFT_REDIRECT_URI", default="")


# Microsoft Teams app + bot (apps.teams_bot). The bot uses the same app
# registration as Microsoft login; its Azure Bot resource is single-tenant,
# homed in our own tenant, so Bot Connector tokens come from that tenant.

MICROSOFT_BOT_TENANT_ID = env("MICROSOFT_BOT_TENANT_ID", default="")
# Teams app id in the app manifest; must never change once the app is published.
TEAMS_APP_ID = "1605cee7-af4c-4236-a20f-221a277e9053"
BACKEND_URL = "https://gaic-now-backend.onrender.com"
FRONTEND_URL = "https://gaic-now-frontend-mu.vercel.app"
# Microsoft AI Cloud Partner Program (MPN) id, from Partner Center; empty until enrolled.
MICROSOFT_PARTNER_ID = env("MICROSOFT_PARTNER_ID", default="")
# Secret the daily job (GitHub Actions) sends to /api/v1/teams/cron/daily/; empty turns
# the endpoint off.
CRON_TOKEN = env("CRON_TOKEN", default="")


# Internationalization

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True


# Static files

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"


# Logging: our apps' INFO and above to the console (Render shows it under Logs).

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"apps": {"handlers": ["console"], "level": "INFO"}},
}

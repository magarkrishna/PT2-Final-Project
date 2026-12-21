"""
Django settings for the SpeakerScore backend.

Environment variables (all optional for local development):
  DJANGO_SECRET_KEY  secret key (a development fallback is used when unset)
  DJANGO_DEBUG       "1"/"true"/"yes"/"on" enables debug mode (default: off)
  DATABASE_URL       PostgreSQL URL, e.g. postgresql://app_user:change_me@db:5432/app_db
                     When unset (or not a PostgreSQL URL) SQLite is used.
  ML_SERVICE_URL     base URL of the ML service (default: http://localhost:5000)
"""

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_bool(name, default=False):
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or (
    "django-insecure-speakerscore-local-development-key-change-me"
)
DEBUG = _env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = ["*"]


# ---------------------------------------------------------------------------
# Applications / middleware
# ---------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "corsheaders",
    "api",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "speakerscore.urls"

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

WSGI_APPLICATION = "speakerscore.wsgi.application"
ASGI_APPLICATION = "speakerscore.asgi.application"


# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

def _sqlite_database():
    return {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }


def _postgres_database_from_url(url):
    """Return a Django PostgreSQL database config parsed from DATABASE_URL, or None."""
    try:
        parsed = urlparse(url)
        port = parsed.port or 5432
    except ValueError:
        return None
    if parsed.scheme not in {"postgres", "postgresql", "pgsql"}:
        return None
    name = unquote(parsed.path.lstrip("/"))
    if not name:
        return None
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": name,
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "",
        "PORT": str(port),
    }


DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DATABASES = {
    "default": (
        _postgres_database_from_url(DATABASE_URL) if DATABASE_URL else None
    )
    or _sqlite_database()
}


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 6},
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

# Media storage for uploaded recordings
MEDIA_ROOT = Path(
    os.environ.get("MEDIA_ROOT") or (BASE_DIR / "media")
)
MEDIA_URL = "/media/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.TokenAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "api.exceptions.api_exception_handler",
}


# ---------------------------------------------------------------------------
# Upload limits (200 MB) / CORS / ML service
# ---------------------------------------------------------------------------

DATA_UPLOAD_MAX_MEMORY_SIZE = 200 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 200 * 1024 * 1024

CORS_ALLOW_ALL_ORIGINS = True

ML_SERVICE_URL = (
    os.environ.get("ML_SERVICE_URL", "http://localhost:5000").strip().rstrip("/")
    or "http://localhost:5000"
)


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
}

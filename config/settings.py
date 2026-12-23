"""Django settings for the Weather-Aware Truck Routing backend.

All environment-specific values come from environment variables (see
`.env.example`; copy it to `.env` in this directory for local development).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-change-me")
# Off unless asked for: production must never run with DEBUG by accident.
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# No relational data is needed yet; SQLite keeps Django happy and is used for
# the DB cache fallback when Redis is not configured.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

REDIS_URL = os.getenv("REDIS_URL", "")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
        }
    }
else:
    # File cache is shared by every worker process on the machine (unlike locmem), so a
    # plan saved by one worker is found by the heatmap request on another.
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
            "LOCATION": os.getenv("CACHE_DIR", str(BASE_DIR / ".cache")),
            "OPTIONS": {"MAX_ENTRIES": 20_000},
        }
    }

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"anon": os.getenv("API_RATE_LIMIT", "60/min")},
}

CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173")

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"

# Optional: point FRONTEND_DIST at a built copy of the frontend to serve it at "/" with
# WhiteNoise (one origin for UI and API). Normally the frontend is hosted on its own and
# calls this API cross-origin, allowed by CORS_ALLOWED_ORIGINS.
FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", "")) if os.getenv("FRONTEND_DIST") else None
if FRONTEND_DIST and FRONTEND_DIST.is_dir():
    WHITENOISE_ROOT = FRONTEND_DIST
    WHITENOISE_INDEX_FILE = True
# Vite puts a content hash in asset file names, so they can be cached forever.
WHITENOISE_IMMUTABLE_FILE_TEST = r"^/?(.*/)?assets/.+-[A-Za-z0-9_-]{8,}\.(js|css|svg|png|woff2?)$"

# Behind a TLS-terminating proxy (Render, Fly, etc.).
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- External services -------------------------------------------------------
# Routing: HERE truck routing when a key is set, otherwise OSRM (no key).
HERE_API_KEY = os.getenv("HERE_API_KEY", "")
HERE_ROUTING_URL = os.getenv("HERE_ROUTING_URL", "https://router.hereapi.com/v8/routes")
OSRM_URL = os.getenv("OSRM_URL", "https://router.project-osrm.org")
# OSRM uses car speeds; scale its durations to approximate a loaded truck.
TRUCK_DURATION_FACTOR = float(os.getenv("TRUCK_DURATION_FACTOR", "1.12"))
PHOTON_URL = os.getenv("PHOTON_URL", "https://photon.komoot.io/api/")
OPEN_METEO_URL = os.getenv("OPEN_METEO_URL", "https://api.open-meteo.com/v1/forecast")
# Weather fallback when Open-Meteo refuses requests (US only). Empty disables it.
NWS_URL = os.getenv("NWS_URL", "https://api.weather.gov")
PLAN_CACHE_SECONDS = int(os.getenv("PLAN_CACHE_SECONDS", "3600"))
HTTP_TIMEOUT_SECONDS = float(os.getenv("HTTP_TIMEOUT_SECONDS", "15"))
WEATHER_CACHE_SECONDS = int(os.getenv("WEATHER_CACHE_SECONDS", "1800"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
}

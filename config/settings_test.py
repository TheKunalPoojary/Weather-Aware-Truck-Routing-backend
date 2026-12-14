"""Test settings: isolated in-memory cache so tests never touch the dev cache directory."""

from .settings import *  # noqa: F403

CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

"""Shared async HTTP client for external APIs."""

import httpx
from django.conf import settings


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=settings.HTTP_TIMEOUT_SECONDS,
        headers={"User-Agent": "weather-aware-truck-routing/0.1"},
    )

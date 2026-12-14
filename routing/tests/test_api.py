from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def valid_payload(**overrides) -> dict:
    payload = {
        "origin": {"lat": 41.8781, "lon": -87.6298, "label": "Chicago, IL"},
        "destination": {"lat": 39.7392, "lon": -104.9903, "label": "Denver, CO"},
        "departure": (timezone.now() + timedelta(hours=2)).isoformat(),
        "load_lbs": 35000,
        "interval_miles": 25,
    }
    payload.update(overrides)
    return payload


def test_health(client):
    response = client.get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "overrides",
    [
        {"interval_miles": 15},
        {"load_lbs": 0},
        {"load_lbs": 90000},
        {"departure": (timezone.now() - timedelta(days=1)).isoformat()},
        {"departure": (timezone.now() + timedelta(days=20)).isoformat()},
        {"destination": {"lat": 41.8781, "lon": -87.6298}},
    ],
)
def test_plan_rejects_invalid_payload(client, overrides):
    response = client.post("/api/plan/", valid_payload(**overrides), format="json")
    assert response.status_code == 400

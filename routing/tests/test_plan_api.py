"""End-to-end tests for /api/plan/ and /api/geocode/ with all upstream APIs faked."""

from datetime import timedelta

import httpx
import pytest
import respx
from django.utils import timezone
from rest_framework.test import APIClient

from .conftest import (
    OPEN_METEO_URL,
    OSRM_URL,
    PHOTON_URL,
    line,
    open_meteo_responder,
    osrm_ok,
    osrm_route,
)

# Three routes from (40, -90) to (40, -86). North is fastest, direct is next, south is slowest.
NORTH = osrm_route(line(40, -90, 41, -88) + line(41, -88, 40, -86)[1:], mph=70)
DIRECT = osrm_route(line(40, -90, 40, -86), mph=50)
SOUTH = osrm_route(line(40, -90, 39, -88) + line(39, -88, 40, -86)[1:], mph=45)


def payload(load_lbs: int = 35_000) -> dict:
    return {
        "origin": {"lat": 40, "lon": -90},
        "destination": {"lat": 40, "lon": -86},
        "departure": (timezone.now() + timedelta(hours=1)).isoformat(),
        "load_lbs": load_lbs,
        "interval_miles": 25,
    }


def windy_north(lat: float, lon: float):
    """Gale (48 mph) north of 40.3N, a breezy 20 mph elsewhere."""
    return (48.0, 0.0, 0.0) if lat > 40.3 else (20.0, 0.0, 0.0)


@pytest.fixture
def api():
    return APIClient()


@respx.mock
def test_plan_recommends_safe_route_over_fast_windy_one(api):
    respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    respx.get(OPEN_METEO_URL).mock(side_effect=open_meteo_responder(windy_north))

    response = api.post("/api/plan/", payload(load_lbs=35_000), format="json")
    assert response.status_code == 200, response.json()
    body = response.json()

    routes = {r["id"]: r for r in body["routes"]}
    assert list(routes) == ["A", "B", "C"]  # fastest first
    # North (A) crosses the gale with a 35k lb load -> No Travel, so direct (B) wins.
    assert routes["A"]["summary"]["max_level"] == 4
    assert body["recommended_id"] == "B"
    assert body["ranking"] == ["B", "C", "A"]
    assert body["blocked"] is False
    assert "Fewest No Travel miles" in body["recommendation_reason"]
    assert body["provider"] == "osrm"

    b = routes["B"]
    assert b["rank"] == 1
    assert b["checkpoints"][0]["mile"] == 0
    assert b["checkpoints"][-1]["mile"] == b["distance_miles"]
    assert all(cp["level"] == 0 for cp in b["checkpoints"])
    assert sum(b["summary"]["miles_by_level"].values()) == pytest.approx(
        b["distance_miles"], abs=0.5
    )
    # Polyline is simplified: a straight line needs only its endpoints.
    assert len(b["polyline"]) == 2

    gale = next(cp for cp in routes["A"]["checkpoints"] if cp["level"] == 4)
    assert gale["reason"] == "Wind 48 mph with 35,000 lb load"


@respx.mock
def test_light_load_changes_the_outcome(api):
    respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    respx.get(OPEN_METEO_URL).mock(side_effect=open_meteo_responder(windy_north))

    body = api.post("/api/plan/", payload(load_lbs=20_000), format="json").json()
    north = next(r for r in body["routes"] if r["id"] == "A")
    # 48 mph with a light load is Severe, not No Travel; direct still wins on severe miles.
    assert north["summary"]["max_level"] == 3
    assert body["recommended_id"] == "B"
    assert "Fewest Severe miles" in body["recommendation_reason"]


@respx.mock
def test_plan_upstream_failure_is_502(api):
    respx.get(url__startswith=OSRM_URL).mock(return_value=httpx.Response(503))
    response = api.post("/api/plan/", payload(), format="json")
    assert response.status_code == 502
    assert "OSRM" in response.json()["detail"]


@respx.mock
def test_plan_no_route_is_422(api):
    respx.get(url__startswith=OSRM_URL).mock(
        return_value=httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )
    assert api.post("/api/plan/", payload(), format="json").status_code == 422


@respx.mock
def test_geocode(api):
    respx.get(PHOTON_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "features": [
                    {
                        "geometry": {"coordinates": [-104.98, 39.74]},
                        "properties": {"name": "Denver", "state": "Colorado", "countrycode": "US"},
                    },
                    {
                        "geometry": {"coordinates": [-104.9, 39.7]},
                        "properties": {"name": "Denver", "state": "Colorado", "countrycode": "US"},
                    },
                ]
            },
        )
    )
    response = api.get("/api/geocode/", {"q": "Denv"})
    assert response.status_code == 200
    assert response.json() == {
        "results": [{"label": "Denver, Colorado, US", "lat": 39.74, "lon": -104.98}]
    }


def test_geocode_requires_query(api):
    assert api.get("/api/geocode/", {"q": "x"}).status_code == 400


@respx.mock
def test_heatmap_for_a_plan(api):
    respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    respx.get(OPEN_METEO_URL).mock(side_effect=open_meteo_responder(windy_north))
    plan_id = api.post("/api/plan/", payload(load_lbs=35_000), format="json").json()["plan_id"]

    response = api.get("/api/heatmap/", {"plan_id": plan_id})
    assert response.status_code == 200
    body = response.json()
    assert body["hours"] == 48
    assert len(body["points"]) == len(body["risk"]) > 0
    assert all(len(row) == 49 for row in body["risk"])
    # Same rules as the checkpoints: the gale north of 40.3N is No Travel for 35k lb.
    for (_lon, lat), row in zip(body["points"], body["risk"], strict=True):
        assert set(row) == ({4} if lat > 40.3 else {0})


def test_heatmap_unknown_plan_is_404(api):
    assert api.get("/api/heatmap/", {"plan_id": "0" * 32}).status_code == 404


def test_heatmap_rejects_malformed_plan_id(api):
    assert api.get("/api/heatmap/", {"plan_id": "../etc"}).status_code == 400

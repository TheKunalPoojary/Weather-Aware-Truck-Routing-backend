from datetime import UTC, datetime

import flexpolyline
import httpx
import pytest
import respx

from routing.domain.models import LatLon
from routing.services.errors import ExternalServiceError, NoRouteFound
from routing.services.routes import fetch_routes

from .conftest import OSRM_URL, line, osrm_ok, osrm_route

ORIGIN = LatLon(40.0, -90.0)
DESTINATION = LatLon(40.0, -86.0)
DEPARTURE = datetime(2026, 12, 14, 8, tzinfo=UTC)

DIRECT = osrm_route(line(40, -90, 40, -86), mph=60)
NORTH = osrm_route(line(40, -90, 41, -88) + line(41, -88, 40, -86)[1:], mph=60)
SOUTH = osrm_route(line(40, -90, 39, -88) + line(39, -88, 40, -86)[1:], mph=60)
SLOW_DIRECT = osrm_route(line(40, -90, 40, -86), mph=55)


async def fetch():
    async with httpx.AsyncClient() as client:
        return await fetch_routes(client, ORIGIN, DESTINATION, 30_000, DEPARTURE)


@respx.mock
async def test_three_distinct_routes_sorted_by_duration():
    respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    routes = await fetch()

    assert [r.id for r in routes] == ["A", "B", "C"]
    assert routes[0].distance_miles == pytest.approx(DIRECT["distance"] / 1609.344)
    durations = [r.duration_seconds for r in routes]
    assert durations == sorted(durations)
    # Progress runs from 0 to the full distance and duration.
    assert routes[0].progress[0] == (0.0, 0.0)
    assert routes[0].progress[-1][0] == pytest.approx(routes[0].distance_miles)
    assert routes[0].progress[-1][1] == pytest.approx(routes[0].duration_seconds)


@respx.mock
async def test_duplicate_alternative_is_dropped_and_detours_fill_in():
    def respond(request: httpx.Request) -> httpx.Response:
        waypoints = request.url.path.rsplit("/", 1)[-1].split(";")
        if len(waypoints) == 2:
            return osrm_ok(DIRECT, SLOW_DIRECT)  # second is the same road
        via_lat = float(waypoints[1].split(",")[1])
        return osrm_ok(NORTH if via_lat > 40 else SOUTH)

    respx.get(url__startswith=OSRM_URL).mock(side_effect=respond)
    routes = await fetch()

    assert len(routes) == 3
    shapes = {
        (round(max(p.lat for p in r.coordinates)), round(min(p.lat for p in r.coordinates)))
        for r in routes
    }
    assert shapes == {(40, 40), (41, 40), (40, 39)}  # direct, north, south


@respx.mock
async def test_detours_much_slower_than_fastest_are_dropped():
    very_slow = osrm_route(line(40, -90, 42, -88) + line(42, -88, 40, -86)[1:], mph=20)

    def respond(request: httpx.Request) -> httpx.Response:
        waypoints = request.url.path.rsplit("/", 1)[-1].split(";")
        return osrm_ok(DIRECT) if len(waypoints) == 2 else osrm_ok(very_slow)

    respx.get(url__startswith=OSRM_URL).mock(side_effect=respond)
    routes = await fetch()
    assert [r.id for r in routes] == ["A"]


@respx.mock
async def test_failed_detour_requests_are_tolerated():
    calls = {"n": 0}

    def respond(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return osrm_ok(DIRECT)
        return httpx.Response(500)

    respx.get(url__startswith=OSRM_URL).mock(side_effect=respond)
    routes = await fetch()
    assert len(routes) == 1


@respx.mock
async def test_truck_duration_factor_applied(test_settings):
    test_settings.TRUCK_DURATION_FACTOR = 1.2
    respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    routes = await fetch()
    assert routes[0].duration_seconds == pytest.approx(DIRECT["duration"] * 1.2)
    assert routes[0].progress[-1][1] == pytest.approx(DIRECT["duration"] * 1.2)


@respx.mock
async def test_no_route():
    respx.get(url__startswith=OSRM_URL).mock(
        return_value=httpx.Response(200, json={"code": "NoRoute", "routes": []})
    )
    with pytest.raises(NoRouteFound):
        await fetch()


@respx.mock
async def test_upstream_error():
    respx.get(url__startswith=OSRM_URL).mock(return_value=httpx.Response(503))
    with pytest.raises(ExternalServiceError):
        await fetch()


def here_section(points: list[tuple[float, float]], spans: list[tuple[int, float, float]]):
    return {
        "polyline": flexpolyline.encode(points),
        "summary": {"length": sum(s[1] for s in spans), "duration": sum(s[2] for s in spans)},
        "spans": [{"offset": o, "length": m, "duration": d} for o, m, d in spans],
    }


@respx.mock
async def test_here_truck_routing(test_settings):
    test_settings.HERE_API_KEY = "test-key"
    test_settings.HERE_ROUTING_URL = "https://here.test/v8/routes"
    route = {
        "sections": [
            here_section([(40, -90), (40, -89)], [(0, 80_000, 3600)]),
            here_section([(40, -89), (40, -88)], [(0, 50_000, 1800), (1, 30_000, 1200)]),
        ]
    }
    mock = respx.get("https://here.test/v8/routes").mock(
        return_value=httpx.Response(200, json={"routes": [route]})
    )
    # Detour requests return nothing, so only the main route is kept.
    respx.get(url__startswith="https://here.test").mock(
        return_value=httpx.Response(200, json={"routes": []})
    )
    routes = await fetch()

    params = mock.calls[0].request.url.params
    assert params["transportMode"] == "truck"
    assert params["vehicle[grossWeight]"] == str(round(30_000 / 2.20462))
    assert params["alternatives"] == "2"

    r = routes[0]
    assert [(p.lat, p.lon) for p in r.coordinates] == [(40, -90), (40, -89), (40, -88)]
    assert r.distance_miles == pytest.approx(160_000 / 1609.344)
    assert r.duration_seconds == 6600
    assert [round(s) for _, s in r.progress] == [0, 3600, 5400, 6600]


@respx.mock
async def test_routes_are_cached():
    mock = respx.get(url__startswith=OSRM_URL).mock(return_value=osrm_ok(NORTH, DIRECT, SOUTH))
    first = await fetch()
    second = await fetch()
    assert mock.call_count == 1
    assert [r.id for r in second] == [r.id for r in first]

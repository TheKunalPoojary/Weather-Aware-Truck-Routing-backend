"""Shared fixtures and fake upstream APIs for tests."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from django.core.cache import cache

from routing.domain.checkpoints import haversine_miles

OSRM_URL = "https://osrm.test"
OPEN_METEO_URL = "https://meteo.test/v1/forecast"
PHOTON_URL = "https://photon.test/api/"
NWS_URL = "https://nws.test"

Weather = tuple[float, float, float]  # wind mph, rain in/hr, snow in/hr


@pytest.fixture(autouse=True)
def test_settings(settings):
    settings.OSRM_URL = OSRM_URL
    settings.OPEN_METEO_URL = OPEN_METEO_URL
    settings.PHOTON_URL = PHOTON_URL
    settings.HERE_API_KEY = ""
    settings.NWS_URL = ""  # fallback off unless a test turns it on
    settings.TRUCK_DURATION_FACTOR = 1.0
    cache.clear()
    yield settings
    cache.clear()


def osrm_route(path: list[tuple[float, float]], mph: float = 60.0) -> dict:
    """An OSRM route along `path` ([(lat, lon), ...]) driven at a constant speed."""
    pairs = zip(path, path[1:], strict=False)
    distances = [haversine_miles(a[0], a[1], b[0], b[1]) * 1609.344 for a, b in pairs]
    durations = [d / 1609.344 / mph * 3600 for d in distances]
    return {
        "distance": sum(distances),
        "duration": sum(durations),
        "geometry": {"coordinates": [[lon, lat] for lat, lon in path]},
        "legs": [{"annotation": {"distance": distances, "duration": durations}}],
    }


def line(lat0: float, lon0: float, lat1: float, lon1: float, steps: int = 40) -> list:
    return [
        (lat0 + (lat1 - lat0) * i / steps, lon0 + (lon1 - lon0) * i / steps)
        for i in range(steps + 1)
    ]


def osrm_ok(*routes: dict) -> httpx.Response:
    return httpx.Response(200, json={"code": "Ok", "routes": list(routes)})


def open_meteo_responder(weather_at: Callable[[float, float], Weather]):
    """respx side effect that answers any multi-location Open-Meteo request."""

    def respond(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        lats = [float(v) for v in params["latitude"].split(",")]
        lons = [float(v) for v in params["longitude"].split(",")]
        start = datetime.fromisoformat(params["start_hour"]).replace(tzinfo=UTC)
        end = datetime.fromisoformat(params["end_hour"]).replace(tzinfo=UTC)
        hours = int((end - start) / timedelta(hours=1)) + 1
        times = [int((start + timedelta(hours=h)).timestamp()) for h in range(hours)]
        locations = []
        for lat, lon in zip(lats, lons, strict=True):
            wind, rain, snow = weather_at(lat, lon)
            locations.append(
                {
                    "latitude": lat,
                    "longitude": lon,
                    "hourly": {
                        "time": times,
                        "wind_speed_10m": [wind] * hours,
                        "rain": [rain] * hours,
                        "showers": [0.0] * hours,
                        "snowfall": [snow] * hours,
                    },
                }
            )
        return httpx.Response(200, json=locations if len(locations) > 1 else locations[0])

    return respond

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from routing.domain.models import LatLon
from routing.services.errors import ExternalServiceError
from routing.services.weather import (
    fetch_forecasts,
    grid_cell,
    hour_window,
    series_for,
)

from .conftest import OPEN_METEO_URL, open_meteo_responder

START = datetime(2026, 12, 14, 8, 20, tzinfo=UTC)
END = START + timedelta(hours=3)


async def fetch(points):
    async with httpx.AsyncClient() as client:
        return await fetch_forecasts(client, points, START, END)


def test_hour_window_covers_partial_hours():
    first, last = hour_window(START, END)
    assert first == datetime(2026, 12, 14, 8, tzinfo=UTC)
    assert last == datetime(2026, 12, 14, 12, tzinfo=UTC)


def test_grid_cell_snaps_to_tenth_degree():
    cell = grid_cell(LatLon(41.8781, -87.6298))
    assert (round(cell.lat, 4), round(cell.lon, 4)) == (41.9, -87.6)


@respx.mock
async def test_nearby_points_share_one_cell_and_one_request():
    route = respx.get(OPEN_METEO_URL).mock(
        side_effect=open_meteo_responder(lambda la, lo: (10, 0, 0))
    )
    points = [LatLon(41.88, -87.63), LatLon(41.87, -87.61), LatLon(41.9, -87.6)]
    forecasts = await fetch(points)

    assert len(forecasts) == 1
    assert route.call_count == 1
    series = series_for(forecasts, points[0])
    assert len(series.times) == 5  # 08:00 .. 12:00
    assert series.samples[0].wind_mph == 10


@respx.mock
async def test_many_points_are_chunked_and_then_cached():
    route = respx.get(OPEN_METEO_URL).mock(
        side_effect=open_meteo_responder(lambda la, lo: (5, 0, 0))
    )
    points = [LatLon(30 + i * 0.1, -90) for i in range(250)]

    first = await fetch(points)
    assert len(first) == 250
    assert route.call_count == 3  # chunks of 100

    second = await fetch(points)
    assert route.call_count == 3  # all from cache
    assert second == first


@respx.mock
async def test_rain_adds_showers_and_missing_hours_are_dropped():
    payload = {
        "hourly": {
            "time": [1797235200, 1797238800, 1797242400],
            "wind_speed_10m": [10, None, 12],
            "rain": [0.1, 0.2, 0.0],
            "showers": [0.05, 0.0, 0.3],
            "snowfall": [0, 0, 0.4],
        }
    }
    respx.get(OPEN_METEO_URL).mock(return_value=httpx.Response(200, json=payload))
    forecasts = await fetch([LatLon(40, -90)])
    series = series_for(forecasts, LatLon(40, -90))

    assert len(series.times) == 2
    assert series.samples[0].rain_in_hr == pytest.approx(0.15)
    assert series.samples[1].rain_in_hr == pytest.approx(0.3)
    assert series.samples[1].snow_in_hr == pytest.approx(0.4)


@respx.mock
async def test_upstream_error_raises():
    respx.get(OPEN_METEO_URL).mock(
        return_value=httpx.Response(429, json={"error": True, "reason": "Too many requests"})
    )
    with pytest.raises(ExternalServiceError, match="429"):
        await fetch([LatLon(40, -90)])

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from routing.domain.models import LatLon
from routing.services.errors import ExternalServiceError
from routing.services.weather import fetch_forecasts, series_for

from .conftest import NWS_URL, OPEN_METEO_URL

START = datetime(2026, 12, 14, 8, tzinfo=UTC)
END = START + timedelta(hours=3)
GRID_URL = f"{NWS_URL}/gridpoints/X/1,1"


def layer(value, period="PT6H"):
    return {"values": [{"validTime": f"2026-12-14T06:00:00+00:00/{period}", "value": value}]}


GRID = {
    "properties": {
        "windSpeed": layer(100),  # km/h
        "quantitativePrecipitation": layer(30.48),  # 0.2 in/hr over 6 h
        "snowfallAmount": layer(0),
    }
}


def block_open_meteo():
    respx.get(OPEN_METEO_URL).mock(
        return_value=httpx.Response(429, json={"reason": "Daily API request limit exceeded"})
    )


async def fetch(points):
    async with httpx.AsyncClient() as client:
        return await fetch_forecasts(client, points, START, END)


@pytest.fixture
def nws_on(settings):
    settings.NWS_URL = NWS_URL


@respx.mock
async def test_nws_is_used_when_open_meteo_refuses(nws_on):
    block_open_meteo()
    respx.get(url__startswith=f"{NWS_URL}/points/").mock(
        return_value=httpx.Response(200, json={"properties": {"forecastGridData": GRID_URL}})
    )
    respx.get(GRID_URL).mock(return_value=httpx.Response(200, json=GRID))

    point = LatLon(41.9, -87.6)
    series = series_for(await fetch([point]), point)

    assert len(series.times) == 4  # 08:00 .. 11:00
    assert series.samples[0].wind_mph == pytest.approx(62.14, abs=0.01)
    assert series.samples[0].rain_in_hr == pytest.approx(0.2)
    assert series.samples[0].snow_in_hr == 0


@respx.mock
async def test_point_without_coverage_borrows_a_near_cell_only(nws_on):
    block_open_meteo()
    respx.get(f"{NWS_URL}/points/49.0,-100.0").mock(
        return_value=httpx.Response(200, json={"properties": {"forecastGridData": GRID_URL}})
    )
    respx.get(url__startswith=f"{NWS_URL}/points/").mock(return_value=httpx.Response(404))
    respx.get(GRID_URL).mock(return_value=httpx.Response(200, json=GRID))

    inside, just_over = LatLon(49.0, -100.0), LatLon(49.5, -100.0)
    forecasts = await fetch([inside, just_over])
    assert series_for(forecasts, just_over) == series_for(forecasts, inside)

    with pytest.raises(ExternalServiceError):
        await fetch([inside, LatLon(55.0, -100.0)])

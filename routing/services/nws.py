"""US National Weather Service fallback, used when Open-Meteo cannot be reached.

Open-Meteo's free daily limit is counted per IP address, so hosts with shared
outbound IPs can be refused through no fault of their own. The NWS API needs no
key but covers the US only and answers one location per request, so points are
snapped to a coarser 0.5 degree grid (~35 miles) to keep the request count low.
"""

import asyncio
import re
from datetime import datetime, timedelta

import httpx
from django.conf import settings
from django.core.cache import cache

from routing.domain.models import LatLon, WeatherSample

from .errors import ExternalServiceError

GRID_DEG = 0.5
MAX_CONCURRENT_REQUESTS = 8
# A point with no coverage (sea, Canada, Mexico) borrows the nearest cell this close.
MAX_BORROW_DEG = 1.0
POINT_CACHE_SECONDS = 24 * 3600
MPH_PER_KMH = 0.621371
MM_PER_INCH = 25.4
# Snow depth to water equivalent, to remove snow from the liquid precipitation total.
SNOW_TO_WATER = 0.1

_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?)?$")

Series = tuple[list[datetime], list[WeatherSample]]


def _cell(point: LatLon) -> LatLon:
    return LatLon(round(point.lat / GRID_DEG) * GRID_DEG, round(point.lon / GRID_DEG) * GRID_DEG)


def _hourly(layer: dict) -> dict[datetime, tuple[float, int]]:
    """Expand 'start/duration' values into {hour: (value, hours in its period)}."""
    out = {}
    for item in layer.get("values", []):
        start_text, duration = item["validTime"].split("/")
        match = _DURATION.match(duration)
        if match is None or item["value"] is None:
            continue
        hours = int(match[1] or 0) * 24 + int(match[2] or 0)
        start = datetime.fromisoformat(start_text)
        for h in range(hours):
            out[start + timedelta(hours=h)] = (item["value"], hours)
    return out


def parse_grid(properties: dict, first: datetime, last: datetime) -> Series:
    wind = _hourly(properties["windSpeed"])  # km/h
    precip = _hourly(properties["quantitativePrecipitation"])  # mm per period
    snow = _hourly(properties["snowfallAmount"])  # mm of depth per period
    times, samples = [], []
    when = first
    while when <= last:
        # Leave out hours missing any value rather than assume calm, dry weather.
        if when in wind and when in precip and when in snow:
            precip_mm, precip_hours = precip[when]
            snow_mm, snow_hours = snow[when]
            snow_rate = snow_mm / snow_hours
            rain_rate = max(0.0, precip_mm / precip_hours - snow_rate * SNOW_TO_WATER)
            times.append(when)
            samples.append(
                WeatherSample(
                    wind_mph=wind[when][0] * MPH_PER_KMH,
                    rain_in_hr=rain_rate / MM_PER_INCH,
                    snow_in_hr=snow_rate / MM_PER_INCH,
                )
            )
        when += timedelta(hours=1)
    return times, samples


async def _get_properties(client: httpx.AsyncClient, url: str) -> dict | None:
    """The response's `properties`, or None where NWS has no coverage."""
    error = "request failed"
    for _ in range(2):  # NWS answers an occasional 500 that succeeds on retry
        try:
            response = await client.get(url, follow_redirects=True)
        except httpx.HTTPError as exc:
            error = f"request failed: {exc}"
            continue
        if response.status_code == 404:
            return None
        if response.status_code < 400:
            return response.json()["properties"]
        error = f"HTTP {response.status_code}"
    raise ExternalServiceError("National Weather Service", error)


async def _fetch_cell(
    client: httpx.AsyncClient, cell: LatLon, first: datetime, last: datetime
) -> Series | None:
    point_key = f"nws:point:{cell.lat}:{cell.lon}"
    grid_url = await cache.aget(point_key)
    if grid_url is None:
        point = await _get_properties(client, f"{settings.NWS_URL}/points/{cell.lat},{cell.lon}")
        grid_url = (point or {}).get("forecastGridData")
        if grid_url is None:
            return None
        await cache.aset(point_key, grid_url, timeout=POINT_CACHE_SECONDS)
    properties = await _get_properties(client, grid_url)
    if properties is None:
        return None
    times, samples = parse_grid(properties, first, last)
    return (times, samples) if times else None


async def fetch_nws(
    client: httpx.AsyncClient, points: list[LatLon], first: datetime, last: datetime
) -> dict[LatLon, Series]:
    """Hourly series for each of `points`. Raises if any point cannot be covered."""
    cells = list(dict.fromkeys(_cell(p) for p in points))
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def run(cell: LatLon) -> Series | ExternalServiceError | None:
        async with semaphore:
            try:
                return await _fetch_cell(client, cell, first, last)
            except ExternalServiceError as exc:
                return exc

    fetched = dict(zip(cells, await asyncio.gather(*(run(c) for c in cells)), strict=True))
    covered = {cell: series for cell, series in fetched.items() if isinstance(series, tuple)}

    result = {}
    for point in points:
        cell = _cell(point)
        if cell not in covered:
            nearest = min(
                covered,
                key=lambda c: (c.lat - cell.lat) ** 2 + (c.lon - cell.lon) ** 2,
                default=None,
            )
            if (
                nearest is None
                or max(abs(nearest.lat - cell.lat), abs(nearest.lon - cell.lon)) > MAX_BORROW_DEG
            ):
                raise ExternalServiceError("National Weather Service", f"no forecast for {cell}")
            cell = nearest
        result[point] = covered[cell]
    return result

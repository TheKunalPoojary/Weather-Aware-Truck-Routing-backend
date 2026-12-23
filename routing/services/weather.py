"""Open-Meteo hourly forecast client.

- Points are snapped to a 0.1 degree grid (~7 miles), so overlapping routes and
  nearby checkpoints share one forecast.
- Many grid cells go in one request; requests run concurrently in chunks.
- Each cell's series for a given hour window is cached.
- Rain = rain + showers (liquid only); snowfall is reported separately, so snow
  is not counted twice the way `precipitation` would count it.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
from django.conf import settings
from django.core.cache import cache

from routing.domain.models import LatLon, WeatherSample

from .errors import ExternalServiceError
from .nws import fetch_nws

logger = logging.getLogger(__name__)

GRID_DEG = 0.1
CHUNK_SIZE = 100
MAX_CONCURRENT_REQUESTS = 6
HOURLY_VARS = ("wind_speed_10m", "rain", "showers", "snowfall")


@dataclass(frozen=True)
class ForecastSeries:
    times: list[datetime]
    samples: list[WeatherSample]


def grid_cell(point: LatLon) -> LatLon:
    return LatLon(round(point.lat / GRID_DEG) * GRID_DEG, round(point.lon / GRID_DEG) * GRID_DEG)


def _normalize(point: LatLon) -> LatLon:
    # Avoid float artifacts like 41.900000000000006 in cache keys and requests.
    return LatLon(round(point.lat, 4), round(point.lon, 4))


def hour_window(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    """Whole UTC hours covering [start, end]."""
    first = start.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    last = end.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    if last < end.astimezone(UTC):
        last += timedelta(hours=1)
    return first, last


def _cache_key(cell: LatLon, first: datetime, last: datetime) -> str:
    return f"wx:{cell.lat}:{cell.lon}:{int(first.timestamp())}:{int(last.timestamp())}"


def _parse(location: dict) -> ForecastSeries:
    hourly = location["hourly"]
    times, samples = [], []
    for i, ts in enumerate(hourly["time"]):
        wind = hourly["wind_speed_10m"][i]
        rain = hourly["rain"][i]
        showers = hourly["showers"][i]
        snow = hourly["snowfall"][i]
        if None in (wind, rain, showers, snow):
            continue  # hour beyond the model's horizon; leave it out rather than guess
        times.append(datetime.fromtimestamp(ts, tz=UTC))
        samples.append(WeatherSample(wind_mph=wind, rain_in_hr=rain + showers, snow_in_hr=snow))
    return ForecastSeries(times=times, samples=samples)


async def _fetch_chunk(
    client: httpx.AsyncClient, cells: list[LatLon], first: datetime, last: datetime
) -> list[ForecastSeries]:
    params = {
        "latitude": ",".join(str(c.lat) for c in cells),
        "longitude": ",".join(str(c.lon) for c in cells),
        "hourly": ",".join(HOURLY_VARS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "timeformat": "unixtime",
        "start_hour": first.strftime("%Y-%m-%dT%H:%M"),
        "end_hour": last.strftime("%Y-%m-%dT%H:%M"),
    }
    try:
        response = await client.get(settings.OPEN_METEO_URL, params=params)
    except httpx.HTTPError as exc:
        raise ExternalServiceError("Open-Meteo", f"request failed: {exc}") from exc
    if response.status_code >= 400:
        reason = response.json().get("reason", "") if response.content else ""
        raise ExternalServiceError("Open-Meteo", f"HTTP {response.status_code} {reason}".strip())

    data = response.json()
    locations = data if isinstance(data, list) else [data]
    if len(locations) != len(cells):
        raise ExternalServiceError("Open-Meteo", "unexpected number of locations in response")
    return [_parse(loc) for loc in locations]


async def fetch_forecasts(
    client: httpx.AsyncClient, points: list[LatLon], start: datetime, end: datetime
) -> dict[LatLon, ForecastSeries]:
    """Hourly forecasts for the grid cells covering `points`, keyed by grid cell."""
    first, last = hour_window(start, end)
    cells = list(dict.fromkeys(_normalize(grid_cell(p)) for p in points))

    keys = {cell: _cache_key(cell, first, last) for cell in cells}
    cached = await cache.aget_many(list(keys.values()))
    result = {cell: cached[key] for cell, key in keys.items() if key in cached}
    missing = [cell for cell in cells if cell not in result]

    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def run(chunk: list[LatLon]) -> list[ForecastSeries]:
        async with semaphore:
            return await _fetch_chunk(client, chunk, first, last)

    chunks = [missing[i : i + CHUNK_SIZE] for i in range(0, len(missing), CHUNK_SIZE)]
    fetched: dict[LatLon, ForecastSeries] = {}
    try:
        for chunk, series_list in zip(
            chunks, await asyncio.gather(*(run(c) for c in chunks)), strict=True
        ):
            fetched.update(zip(chunk, series_list, strict=True))
    except ExternalServiceError as exc:
        if not settings.NWS_URL:
            raise
        logger.warning("%s; using the National Weather Service instead", exc)
        fallback = await fetch_nws(client, missing, first, last)
        fetched = {cell: ForecastSeries(*series) for cell, series in fallback.items()}

    if fetched:
        await cache.aset_many(
            {keys[cell]: series for cell, series in fetched.items()},
            timeout=settings.WEATHER_CACHE_SECONDS,
        )
    result.update(fetched)
    return result


def series_for(forecasts: dict[LatLon, ForecastSeries], point: LatLon) -> ForecastSeries:
    return forecasts[_normalize(grid_cell(point))]

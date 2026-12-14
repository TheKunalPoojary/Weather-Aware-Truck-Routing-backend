"""Fetch 3 route options from a routing provider.

Providers:
- HERE Routing v8 in truck mode (used when HERE_API_KEY is set). Honors gross weight.
- OSRM (public demo server by default, no key). Car profile, so durations are
  scaled by TRUCK_DURATION_FACTOR to approximate truck speeds.

Providers rarely return 3 genuinely different routes, so if fewer than 3 come
back we ask for routes through via-points beside the trip midpoint, and drop
candidates that mostly overlap a route we already have or that are much slower.
"""

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime

import flexpolyline
import httpx
from django.conf import settings
from django.core.cache import cache

from routing.domain.geometry import detour_via_points, overlap_ratio
from routing.domain.models import LatLon, Route

from .errors import ExternalServiceError, NoRouteFound

logger = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344
LBS_PER_KG = 2.20462
ROUTE_COUNT = 3
ROUTE_IDS = "ABC"
MAX_OVERLAP = 0.85  # candidates sharing more than this with an existing route are duplicates
MAX_SLOWDOWN = 1.5  # candidates slower than this x the fastest route are dropped
DETOUR_FRACTIONS = (0.15, 0.3)
ROUTE_CACHE_SECONDS = 6 * 3600


@dataclass
class RawRoute:
    coordinates: list[LatLon]
    distance_miles: float
    duration_seconds: float
    progress: list[tuple[float, float]]


# --- OSRM --------------------------------------------------------------------


async def _osrm(
    client: httpx.AsyncClient, points: list[LatLon], alternatives: bool
) -> list[RawRoute]:
    coords = ";".join(f"{p.lon},{p.lat}" for p in points)
    url = f"{settings.OSRM_URL}/route/v1/driving/{coords}"
    params = {
        "alternatives": "3" if alternatives else "false",
        "overview": "full",
        "geometries": "geojson",
        "annotations": "distance,duration",
        "steps": "false",
    }
    data = await _get_json(client, "OSRM", url, params)
    if data.get("code") == "NoRoute":
        return []
    if data.get("code") != "Ok":
        raise ExternalServiceError("OSRM", data.get("message", data.get("code", "unknown error")))

    factor = settings.TRUCK_DURATION_FACTOR
    routes = []
    for r in data["routes"]:
        coordinates = [LatLon(lat, lon) for lon, lat in r["geometry"]["coordinates"]]
        progress = [(0.0, 0.0)]
        for leg in r["legs"]:
            annotation = leg["annotation"]
            for meters, seconds in zip(annotation["distance"], annotation["duration"], strict=True):
                miles, elapsed = progress[-1]
                progress.append((miles + meters / METERS_PER_MILE, elapsed + seconds * factor))
        routes.append(
            RawRoute(
                coordinates=coordinates,
                distance_miles=r["distance"] / METERS_PER_MILE,
                duration_seconds=r["duration"] * factor,
                progress=progress,
            )
        )
    return routes


# --- HERE --------------------------------------------------------------------


async def _here(
    client: httpx.AsyncClient,
    points: list[LatLon],
    alternatives: bool,
    load_lbs: int,
    departure: datetime,
) -> list[RawRoute]:
    params: list[tuple[str, str]] = [
        ("transportMode", "truck"),
        ("origin", f"{points[0].lat},{points[0].lon}"),
        ("destination", f"{points[-1].lat},{points[-1].lon}"),
        ("return", "polyline,summary"),
        ("spans", "length,duration"),
        ("departureTime", departure.isoformat()),
        ("vehicle[grossWeight]", str(round(load_lbs / LBS_PER_KG))),
        ("apikey", settings.HERE_API_KEY),
    ]
    params += [("via", f"{p.lat},{p.lon}!passThrough=true") for p in points[1:-1]]
    if alternatives:
        params.append(("alternatives", str(ROUTE_COUNT - 1)))

    data = await _get_json(client, "HERE", settings.HERE_ROUTING_URL, params)
    return [_here_route(r) for r in data.get("routes", [])]


def _here_route(route: dict) -> RawRoute:
    coordinates: list[LatLon] = []
    progress = [(0.0, 0.0)]
    distance_m = duration_s = 0.0
    for section in route["sections"]:
        section_coords = [LatLon(lat, lon) for lat, lon in flexpolyline.decode(section["polyline"])]
        # Sections share their boundary point; skip the duplicate.
        coordinates.extend(section_coords[1:] if coordinates else section_coords)
        for span in section.get("spans", []):
            miles, elapsed = progress[-1]
            progress.append((miles + span["length"] / METERS_PER_MILE, elapsed + span["duration"]))
        distance_m += section["summary"]["length"]
        duration_s += section["summary"]["duration"]
    return RawRoute(
        coordinates=coordinates,
        distance_miles=distance_m / METERS_PER_MILE,
        duration_seconds=duration_s,
        progress=progress,
    )


# --- shared ------------------------------------------------------------------


async def _get_json(client: httpx.AsyncClient, service: str, url: str, params) -> dict:
    try:
        response = await client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise ExternalServiceError(service, f"request failed: {exc}") from exc
    if response.status_code >= 400:
        # Avoid echoing query params: they can include API keys.
        raise ExternalServiceError(service, f"HTTP {response.status_code}")
    return response.json()


def provider_name() -> str:
    return "here" if settings.HERE_API_KEY else "osrm"


async def _request(
    client: httpx.AsyncClient,
    points: list[LatLon],
    alternatives: bool,
    load_lbs: int,
    departure: datetime,
) -> list[RawRoute]:
    if provider_name() == "here":
        return await _here(client, points, alternatives, load_lbs, departure)
    return await _osrm(client, points, alternatives)


def _is_distinct(candidate: RawRoute, chosen: list[RawRoute]) -> bool:
    return all(
        overlap_ratio(candidate.coordinates, existing.coordinates) <= MAX_OVERLAP
        for existing in chosen
    )


async def fetch_routes(
    client: httpx.AsyncClient,
    origin: LatLon,
    destination: LatLon,
    load_lbs: int,
    departure: datetime,
) -> list[Route]:
    """Return up to 3 distinct routes, fastest first, with ids A, B, C.

    Cached, so changing only the sampling interval (or, with OSRM, the load) is fast.
    """
    key = _cache_key(origin, destination, load_lbs, departure)
    if (hit := await cache.aget(key)) is not None:
        return hit
    routes = await _fetch_routes(client, origin, destination, load_lbs, departure)
    await cache.aset(key, routes, timeout=ROUTE_CACHE_SECONDS)
    return routes


def _cache_key(origin: LatLon, destination: LatLon, load_lbs: int, departure: datetime) -> str:
    key = f"routes:{provider_name()}:{origin.lat:.5f},{origin.lon:.5f}:"
    key += f"{destination.lat:.5f},{destination.lon:.5f}"
    if provider_name() == "here":
        # HERE truck routes depend on weight and (traffic-aware) departure hour.
        key += f":{load_lbs}:{departure.strftime('%Y%m%d%H')}"
    return key


async def _fetch_routes(
    client: httpx.AsyncClient,
    origin: LatLon,
    destination: LatLon,
    load_lbs: int,
    departure: datetime,
) -> list[Route]:
    candidates = await _request(client, [origin, destination], True, load_lbs, departure)
    if not candidates:
        raise NoRouteFound("No drivable route between origin and destination.")

    candidates.sort(key=lambda r: r.duration_seconds)
    fastest = candidates[0].duration_seconds
    chosen: list[RawRoute] = []
    for c in candidates:
        if len(chosen) < ROUTE_COUNT and _is_distinct(c, chosen):
            chosen.append(c)

    if len(chosen) < ROUTE_COUNT:
        vias = [v for f in DETOUR_FRACTIONS for v in detour_via_points(origin, destination, f)]
        results = await asyncio.gather(
            *(_request(client, [origin, v, destination], False, load_lbs, departure) for v in vias),
            return_exceptions=True,
        )
        detours = []
        for result in results:
            if isinstance(result, Exception):
                logger.warning("Detour route request failed: %s", result)
                continue
            detours.extend(result)
        detours.sort(key=lambda r: r.duration_seconds)
        for d in detours:
            if len(chosen) >= ROUTE_COUNT:
                break
            if d.duration_seconds <= fastest * MAX_SLOWDOWN and _is_distinct(d, chosen):
                chosen.append(d)

    chosen.sort(key=lambda r: r.duration_seconds)
    return [
        Route(
            id=ROUTE_IDS[i],
            coordinates=r.coordinates,
            distance_miles=r.distance_miles,
            duration_seconds=r.duration_seconds,
            progress=r.progress,
        )
        for i, r in enumerate(chosen)
    ]

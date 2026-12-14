"""Place checkpoints every N miles along a route and interpolate their ETAs.

Distances along the route use the routing provider's reported distance as the
source of truth. The polyline's own haversine length is only used to find
where a given mile falls on the line, scaled to match the reported distance.

Each checkpoint stands for the stretch of road around it: half the gap to the
previous checkpoint plus half the gap to the next. So the origin and
destination each cover half a segment, and segment miles add up exactly to
the route length.
"""

import math
from collections.abc import Sequence
from datetime import datetime, timedelta

from .models import Checkpoint, LatLon, Route
from .numeric import interpolate

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(min(1.0, a)))


def cumulative_miles(coords: Sequence[LatLon]) -> list[float]:
    """Running haversine distance at each vertex, starting at 0."""
    out = [0.0]
    for a, b in zip(coords, coords[1:], strict=False):
        out.append(out[-1] + haversine_miles(a.lat, a.lon, b.lat, b.lon))
    return out


def point_at(coords: Sequence[LatLon], cum: Sequence[float], miles: float) -> LatLon:
    """Position on the polyline `miles` from the start (in polyline miles)."""
    lat = interpolate(cum, [c.lat for c in coords], miles)
    lon = interpolate(cum, [c.lon for c in coords], miles)
    return LatLon(lat, lon)


def checkpoint_marks(total_miles: float, interval_miles: float) -> list[float]:
    """0, N, 2N, ... below the total, then the total itself."""
    if interval_miles <= 0:
        raise ValueError("interval_miles must be positive")
    count = math.ceil(total_miles / interval_miles)
    marks = [i * interval_miles for i in range(count)]
    marks.append(total_miles)
    return marks if total_miles > 0 else [0.0]


def elapsed_seconds_at(route: Route, miles: float) -> float:
    """Travel time from the start to `miles`, using per-segment progress if available."""
    if len(route.progress) >= 2:
        xs, ys = zip(*route.progress, strict=True)
        return interpolate(xs, ys, miles)
    if route.distance_miles <= 0:
        return 0.0
    return route.duration_seconds * min(1.0, miles / route.distance_miles)


def build_checkpoints(route: Route, interval_miles: int, departure: datetime) -> list[Checkpoint]:
    if len(route.coordinates) < 2:
        raise ValueError("route needs at least two coordinates")

    cum = cumulative_miles(route.coordinates)
    geometry_total = cum[-1]
    total = route.distance_miles if route.distance_miles > 0 else geometry_total
    scale = geometry_total / total if total > 0 else 0.0

    marks = checkpoint_marks(total, interval_miles)
    checkpoints = []
    for i, mile in enumerate(marks):
        before = (mile - marks[i - 1]) / 2 if i > 0 else 0.0
        after = (marks[i + 1] - mile) / 2 if i + 1 < len(marks) else 0.0
        checkpoints.append(
            Checkpoint(
                position=point_at(route.coordinates, cum, mile * scale),
                mile=mile,
                segment_miles=before + after,
                eta=departure + timedelta(seconds=elapsed_seconds_at(route, mile)),
            )
        )
    return checkpoints

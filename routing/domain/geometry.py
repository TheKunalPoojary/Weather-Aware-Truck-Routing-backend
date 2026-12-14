"""Polyline helpers: simplification, overlap between routes, detour via-points."""

import math
from collections.abc import Sequence

from .models import LatLon

# ~0.0005 degrees is ~55 m: invisible at route zoom levels, cuts most vertices.
SIMPLIFY_TOLERANCE_DEG = 0.0005
# Grid size for comparing routes; ~0.05 degrees is ~3.5 miles.
OVERLAP_CELL_DEG = 0.05


def _perpendicular_distance(p: LatLon, a: LatLon, b: LatLon) -> float:
    """Distance from p to segment ab in degrees, with longitude scaled by cos(lat)."""
    k = math.cos(math.radians(p.lat))
    ax, ay = a.lon * k, a.lat
    bx, by = b.lon * k, b.lat
    px, py = p.lon * k, p.lat
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def simplify(coords: Sequence[LatLon], tolerance: float = SIMPLIFY_TOLERANCE_DEG) -> list[LatLon]:
    """Ramer-Douglas-Peucker, iterative so long routes cannot hit the recursion limit."""
    n = len(coords)
    if n <= 2:
        return list(coords)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        best_i, best_d = -1, tolerance
        for i in range(start + 1, end):
            d = _perpendicular_distance(coords[i], coords[start], coords[end])
            if d > best_d:
                best_i, best_d = i, d
        if best_i != -1:
            keep[best_i] = True
            stack.append((start, best_i))
            stack.append((best_i, end))
    return [c for c, k in zip(coords, keep, strict=True) if k]


def route_cells(coords: Sequence[LatLon], cell: float = OVERLAP_CELL_DEG) -> set[tuple[int, int]]:
    return {(math.floor(c.lat / cell), math.floor(c.lon / cell)) for c in coords}


def overlap_ratio(a: Sequence[LatLon], b: Sequence[LatLon]) -> float:
    """Share of the smaller route's grid cells that the other route also passes through."""
    ca, cb = route_cells(a), route_cells(b)
    if not ca or not cb:
        return 0.0
    return len(ca & cb) / min(len(ca), len(cb))


def detour_via_points(origin: LatLon, destination: LatLon, fraction: float) -> list[LatLon]:
    """Two points beside the trip midpoint, offset left and right by `fraction` of the trip length.

    Used to force alternative routes when the provider returns fewer than three.
    """
    mid_lat = (origin.lat + destination.lat) / 2
    mid_lon = (origin.lon + destination.lon) / 2
    k = math.cos(math.radians(mid_lat)) or 1e-9
    # Direction vector in a locally flat frame (x = lon * k, y = lat).
    dx = (destination.lon - origin.lon) * k
    dy = destination.lat - origin.lat
    length = math.hypot(dx, dy)
    if length == 0:
        return []
    # Unit normal, scaled to the requested share of the straight-line trip.
    nx, ny = -dy / length, dx / length
    offset = fraction * length
    return [
        LatLon(mid_lat + sign * ny * offset, mid_lon + sign * nx * offset / k) for sign in (1, -1)
    ]

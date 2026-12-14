"""Grid of weather sample points covering the band around a trip's routes.

The grid is aligned to multiples of 0.1 degrees, the same grid the weather
service snaps to, so every heatmap point maps to exactly one forecast and no
two points share one. Spacing grows with the corridor's size so the number of
points (and weather lookups) stays roughly constant for short and long trips.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .checkpoints import cumulative_miles, point_at
from .models import LatLon

MILES_PER_DEG_LAT = 69.05
WEATHER_GRID_DEG = 0.1
MIN_STEP_MILES = 7.0
MAX_STEP_MILES = 60.0


@dataclass(frozen=True)
class CorridorGrid:
    points: list[LatLon]
    lat_step: float
    lon_step: float
    step_miles: float


def _snap_step(degrees: float) -> float:
    """Round a step to a whole number of weather grid cells (at least one)."""
    return round(max(1, round(degrees / WEATHER_GRID_DEG)) * WEATHER_GRID_DEG, 1)


def _resample(coords: Sequence[LatLon], spacing_miles: float) -> list[LatLon]:
    cum = cumulative_miles(coords)
    total = cum[-1]
    count = max(1, math.ceil(total / spacing_miles))
    return [point_at(coords, cum, total * i / count) for i in range(count + 1)]


def _grid_for_step(
    routes: Sequence[Sequence[LatLon]], buffer_miles: float, step_miles: float, mid_lat: float
) -> CorridorGrid:
    cos_mid = max(0.1, math.cos(math.radians(mid_lat)))
    lat_step = _snap_step(step_miles / MILES_PER_DEG_LAT)
    lon_step = _snap_step(step_miles / (MILES_PER_DEG_LAT * cos_mid))

    # With wide spacing, a narrow buffer could leave gaps between cells along the route.
    buffer_miles = max(buffer_miles, 0.75 * step_miles)

    cells: set[tuple[int, int]] = set()
    for route in routes:
        if len(route) < 2:
            continue
        for p in _resample(route, step_miles / 2):
            ci = round(p.lat / lat_step)
            cj = round(p.lon / lon_step)
            miles_per_lon = MILES_PER_DEG_LAT * max(0.1, math.cos(math.radians(p.lat)))
            ri = math.ceil(buffer_miles / (lat_step * MILES_PER_DEG_LAT))
            rj = math.ceil(buffer_miles / (lon_step * miles_per_lon))
            for di in range(-ri, ri + 1):
                for dj in range(-rj, rj + 1):
                    # Keep cells whose centre is within the buffer (flat-earth math is fine here).
                    dy = ((ci + di) * lat_step - p.lat) * MILES_PER_DEG_LAT
                    dx = ((cj + dj) * lon_step - p.lon) * miles_per_lon
                    if dx * dx + dy * dy <= buffer_miles * buffer_miles:
                        cells.add((ci + di, cj + dj))

    points = [LatLon(round(i * lat_step, 4), round(j * lon_step, 4)) for i, j in sorted(cells)]
    return CorridorGrid(points=points, lat_step=lat_step, lon_step=lon_step, step_miles=step_miles)


def corridor_grid(
    routes: Sequence[Sequence[LatLon]], buffer_miles: float, target_points: int
) -> CorridorGrid:
    """Grid points within `buffer_miles` of any route, about `target_points` of them."""
    all_points = [p for r in routes for p in r]
    if not all_points:
        return CorridorGrid(points=[], lat_step=0, lon_step=0, step_miles=0)

    mid_lat = (min(p.lat for p in all_points) + max(p.lat for p in all_points)) / 2
    route_miles = sum(cumulative_miles(r)[-1] for r in routes if len(r) >= 2)
    # Corridor area ~ length x width; overlapping routes make this an overestimate, which is fine.
    area = max(route_miles, 1.0) * 2 * buffer_miles
    step = min(MAX_STEP_MILES, max(MIN_STEP_MILES, math.sqrt(area / target_points)))

    grid = _grid_for_step(routes, buffer_miles, step, mid_lat)
    # Snapping to 0.1 degree can overshoot; widen the spacing until we are near the target.
    while len(grid.points) > target_points * 1.5 and step < MAX_STEP_MILES:
        step = min(MAX_STEP_MILES, step * 1.25)
        grid = _grid_for_step(routes, buffer_miles, step, mid_lat)
    return grid

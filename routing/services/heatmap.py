"""Corridor heatmap: risk level at each grid point for every hour 0..48 after departure.

The response is compact arrays (points plus one row of 49 risk levels per point);
the frontend turns them into GeoJSON so the forecast slider only changes which
hour the heatmap layer reads, with no refetch.
"""

from datetime import datetime, timedelta

from django.core.cache import cache

from routing.domain.corridor import corridor_grid
from routing.domain.forecast import sample_at
from routing.domain.models import LatLon
from routing.domain.risk import assess

from .http import make_client
from .planner import plan_cache_key
from .weather import fetch_forecasts, series_for

HEATMAP_HOURS = 48
CORRIDOR_BUFFER_MILES = 30
TARGET_POINTS = 500


class PlanNotFound(Exception):
    pass


async def build_heatmap(plan_id: str) -> dict:
    context = await cache.aget(plan_cache_key(plan_id))
    if context is None:
        raise PlanNotFound(plan_id)

    departure = datetime.fromisoformat(context["departure"])
    load_lbs = context["load_lbs"]
    routes = [[LatLon(lat, lon) for lat, lon in coords] for coords in context["routes"].values()]

    grid = corridor_grid(routes, CORRIDOR_BUFFER_MILES, TARGET_POINTS)
    hours = [departure + timedelta(hours=h) for h in range(HEATMAP_HOURS + 1)]

    async with make_client() as client:
        forecasts = await fetch_forecasts(client, grid.points, hours[0], hours[-1])

    risk = []
    for point in grid.points:
        series = series_for(forecasts, point)
        risk.append(
            [int(assess(sample_at(series.times, series.samples, t), load_lbs).level) for t in hours]
        )

    return {
        "plan_id": plan_id,
        "departure": departure.isoformat(),
        "hours": HEATMAP_HOURS,
        "step_miles": round(grid.step_miles, 1),
        "points": [[p.lon, p.lat] for p in grid.points],
        "risk": risk,
    }

"""Build a full trip plan: routes -> checkpoints -> weather at ETA -> risk -> recommendation."""

import uuid
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.core.cache import cache

from routing.domain.checkpoints import build_checkpoints
from routing.domain.forecast import sample_at
from routing.domain.geometry import simplify
from routing.domain.models import Checkpoint, LatLon, Route
from routing.domain.recommend import Recommendation, RouteSummary, recommend, summarize
from routing.domain.risk import assess

from .http import make_client
from .routes import fetch_routes, provider_name
from .weather import fetch_forecasts, series_for


@dataclass(frozen=True)
class PlanInput:
    origin: LatLon
    destination: LatLon
    departure: datetime
    load_lbs: int
    interval_miles: int


def plan_cache_key(plan_id: str) -> str:
    return f"plan:{plan_id}"


async def build_plan(inp: PlanInput) -> dict:
    async with make_client() as client:
        routes = await fetch_routes(
            client, inp.origin, inp.destination, inp.load_lbs, inp.departure
        )
        checkpoints = {
            r.id: build_checkpoints(r, inp.interval_miles, inp.departure) for r in routes
        }
        all_cps = [cp for cps in checkpoints.values() for cp in cps]
        last_eta = max(cp.eta for cp in all_cps)
        forecasts = await fetch_forecasts(
            client, [cp.position for cp in all_cps], inp.departure, last_eta
        )

    for cp in all_cps:
        series = series_for(forecasts, cp.position)
        cp.weather = sample_at(series.times, series.samples, cp.eta)
        cp.risk = assess(cp.weather, inp.load_lbs)

    summaries = {r.id: summarize(r, checkpoints[r.id]) for r in routes}
    rec = recommend(list(summaries.values()))
    simplified = {r.id: simplify(r.coordinates) for r in routes}

    plan_id = uuid.uuid4().hex
    await cache.aset(
        plan_cache_key(plan_id),
        {
            "routes": {rid: [(p.lat, p.lon) for p in coords] for rid, coords in simplified.items()},
            "departure": inp.departure.isoformat(),
            "load_lbs": inp.load_lbs,
        },
        timeout=settings.PLAN_CACHE_SECONDS,
    )

    return {
        "plan_id": plan_id,
        "provider": provider_name(),
        "departure": inp.departure.isoformat(),
        "load_lbs": inp.load_lbs,
        "interval_miles": inp.interval_miles,
        "recommended_id": rec.route_id,
        "recommendation_reason": rec.reason,
        "ranking": rec.ranking,
        "blocked": rec.blocked,
        "routes": [
            _route_json(r, simplified[r.id], checkpoints[r.id], summaries[r.id], rec)
            for r in routes
        ],
    }


def _route_json(
    route: Route,
    simplified: list[LatLon],
    checkpoints: list[Checkpoint],
    summary: RouteSummary,
    rec: Recommendation,
) -> dict:
    return {
        "id": route.id,
        "rank": rec.ranking.index(route.id) + 1,
        "polyline": [[round(p.lon, 5), round(p.lat, 5)] for p in simplified],
        "distance_miles": round(route.distance_miles, 1),
        "duration_seconds": round(route.duration_seconds),
        "summary": {
            "miles_by_level": {
                int(level): round(miles, 1) for level, miles in summary.miles_by_level.items()
            },
            "avg_risk": round(summary.avg_risk, 2),
            "max_level": int(summary.max_level),
        },
        "checkpoints": [_checkpoint_json(cp) for cp in checkpoints],
    }


def _checkpoint_json(cp: Checkpoint) -> dict:
    assert cp.weather is not None and cp.risk is not None
    return {
        "lat": round(cp.position.lat, 5),
        "lon": round(cp.position.lon, 5),
        "mile": round(cp.mile, 1),
        "eta": cp.eta.isoformat(),
        "weather": {
            "wind_mph": round(cp.weather.wind_mph, 1),
            "rain_in_hr": round(cp.weather.rain_in_hr, 3),
            "snow_in_hr": round(cp.weather.snow_in_hr, 2),
        },
        "level": int(cp.risk.level),
        "levels": {
            "wind": int(cp.risk.wind),
            "rain": int(cp.risk.rain),
            "snow": int(cp.risk.snow),
        },
        "reason": cp.risk.reason,
    }

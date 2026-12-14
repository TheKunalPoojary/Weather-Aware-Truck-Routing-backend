"""Route summaries and ranking.

Routes are ranked by this key, lowest first:

    (no_travel_miles, severe_miles, high_miles, avg_risk, duration_seconds)

This follows the spec's order (fewest Severe miles, fewest High miles, lowest
average risk, shortest time), with No Travel miles checked before Severe so a
route that crosses a No Travel zone never wins over one that does not.
Miles are rounded to 0.1 and average risk to 0.01 so tiny float differences
do not decide the ranking.
"""

from dataclasses import dataclass

from .models import Checkpoint, RiskLevel, Route

MILES_PRECISION = 1
AVG_RISK_PRECISION = 2


@dataclass(frozen=True)
class RouteSummary:
    route_id: str
    distance_miles: float
    duration_seconds: float
    miles_by_level: dict[RiskLevel, float]
    avg_risk: float  # distance-weighted, 0 (Low) .. 4 (No Travel)
    max_level: RiskLevel

    def miles(self, level: RiskLevel) -> float:
        return round(self.miles_by_level.get(level, 0.0), MILES_PRECISION)

    def rank_key(self) -> tuple[float, float, float, float, float]:
        return (
            self.miles(RiskLevel.NO_TRAVEL),
            self.miles(RiskLevel.SEVERE),
            self.miles(RiskLevel.HIGH),
            round(self.avg_risk, AVG_RISK_PRECISION),
            self.duration_seconds,
        )


@dataclass(frozen=True)
class Recommendation:
    route_id: str
    reason: str
    ranking: list[str]  # route ids, best first
    blocked: bool  # True if even the best route crosses No Travel conditions


def summarize(route: Route, checkpoints: list[Checkpoint]) -> RouteSummary:
    if not checkpoints:
        raise ValueError(f"route {route.id} has no checkpoints")

    miles_by_level = {level: 0.0 for level in RiskLevel}
    weighted = 0.0
    total = 0.0
    for cp in checkpoints:
        if cp.risk is None:
            raise ValueError(f"checkpoint at mile {cp.mile} on route {route.id} has no risk")
        miles_by_level[cp.risk.level] += cp.segment_miles
        weighted += cp.risk.level * cp.segment_miles
        total += cp.segment_miles

    return RouteSummary(
        route_id=route.id,
        distance_miles=route.distance_miles,
        duration_seconds=route.duration_seconds,
        miles_by_level=miles_by_level,
        avg_risk=weighted / total if total > 0 else 0.0,
        max_level=max(cp.risk.level for cp in checkpoints),
    )


def recommend(summaries: list[RouteSummary]) -> Recommendation:
    if not summaries:
        raise ValueError("no routes to rank")

    ranked = sorted(summaries, key=RouteSummary.rank_key)
    best = ranked[0]
    blocked = best.miles(RiskLevel.NO_TRAVEL) > 0
    reason = _reason(best, ranked[1] if len(ranked) > 1 else None)
    # If a faster route lost, say why: that is the trade-off a driver cares about.
    fastest = min(summaries, key=lambda s: s.duration_seconds)
    if fastest.duration_seconds < best.duration_seconds and fastest not in ranked[:2]:
        reason += " " + _reason(best, fastest)
    if blocked:
        reason = "Every route crosses No Travel conditions; consider delaying departure. " + reason
    return Recommendation(
        route_id=best.route_id,
        reason=reason,
        ranking=[s.route_id for s in ranked],
        blocked=blocked,
    )


def _reason(best: RouteSummary, runner_up: RouteSummary | None) -> str:
    if runner_up is None:
        return "Only route available."

    # One entry per rank_key component, in the same order.
    criteria = (
        ("Fewest No Travel miles", lambda s: f"{s.miles(RiskLevel.NO_TRAVEL):.1f} mi"),
        ("Fewest Severe miles", lambda s: f"{s.miles(RiskLevel.SEVERE):.1f} mi"),
        ("Fewest High miles", lambda s: f"{s.miles(RiskLevel.HIGH):.1f} mi"),
        ("Lowest average risk", lambda s: f"{s.avg_risk:.2f}"),
        ("Shortest travel time", lambda s: _hours(s.duration_seconds)),
    )
    keys = zip(criteria, best.rank_key(), runner_up.rank_key(), strict=True)
    for (title, fmt), a, b in keys:
        if a != b:
            return f"{title}: {fmt(best)} vs {fmt(runner_up)} on route {runner_up.route_id}."
    return f"Tied with route {runner_up.route_id} on every criterion."


def _hours(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes // 60}h {minutes % 60:02d}m"

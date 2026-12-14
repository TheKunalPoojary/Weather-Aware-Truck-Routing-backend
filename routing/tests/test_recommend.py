from datetime import UTC, datetime

import pytest

from routing.domain.models import Checkpoint, LatLon, RiskAssessment, Route
from routing.domain.models import RiskLevel as R
from routing.domain.recommend import RouteSummary, recommend, summarize

ETA = datetime(2026, 12, 14, tzinfo=UTC)


def checkpoint(level: R, segment_miles: float) -> Checkpoint:
    return Checkpoint(
        position=LatLon(0, 0),
        mile=0,
        segment_miles=segment_miles,
        eta=ETA,
        risk=RiskAssessment(level=level, wind=level, rain=R.LOW, snow=R.LOW, reason=""),
    )


def summary(route_id: str, hours: float = 10, **miles: float) -> RouteSummary:
    """Build a summary from per-level miles, e.g. summary("A", severe=10, low=90)."""
    by_level = {level: miles.get(level.name.lower(), 0.0) for level in R}
    total = sum(by_level.values()) or 1
    return RouteSummary(
        route_id=route_id,
        distance_miles=total,
        duration_seconds=hours * 3600,
        miles_by_level=by_level,
        avg_risk=sum(level * m for level, m in by_level.items()) / total,
        max_level=max((lvl for lvl, m in by_level.items() if m > 0), default=R.LOW),
    )


def test_summarize_weights_by_segment_miles():
    route = Route(id="A", coordinates=[], distance_miles=100, duration_seconds=7200)
    cps = [checkpoint(R.LOW, 50), checkpoint(R.HIGH, 25), checkpoint(R.SEVERE, 25)]
    s = summarize(route, cps)

    assert s.miles_by_level[R.LOW] == 50
    assert s.miles_by_level[R.HIGH] == 25
    assert s.miles_by_level[R.SEVERE] == 25
    assert s.miles_by_level[R.NO_TRAVEL] == 0
    assert s.avg_risk == pytest.approx((0 * 50 + 2 * 25 + 3 * 25) / 100)
    assert s.max_level == R.SEVERE


def test_summarize_requires_risk():
    route = Route(id="A", coordinates=[], distance_miles=10, duration_seconds=60)
    cp = checkpoint(R.LOW, 10)
    cp.risk = None
    with pytest.raises(ValueError):
        summarize(route, [cp])


def test_fewest_severe_miles_wins_over_faster_route():
    fast = summary("A", hours=8, severe=20, low=80)
    safe = summary("B", hours=12, high=50, low=50)
    rec = recommend([fast, safe])
    assert rec.route_id == "B"
    assert rec.ranking == ["B", "A"]
    assert rec.reason == "Fewest Severe miles: 0.0 mi vs 20.0 mi on route A."


def test_fewest_high_miles_breaks_severe_tie():
    rec = recommend([summary("A", high=30, low=70), summary("B", high=10, moderate=90)])
    assert rec.route_id == "B"
    assert rec.reason.startswith("Fewest High miles")


def test_average_risk_breaks_high_tie():
    rec = recommend([summary("A", moderate=100), summary("B", moderate=40, low=60)])
    assert rec.route_id == "B"
    assert rec.reason.startswith("Lowest average risk")


def test_travel_time_breaks_full_risk_tie():
    rec = recommend([summary("A", hours=11, low=100), summary("B", hours=10, low=100)])
    assert rec.route_id == "B"
    assert rec.reason == "Shortest travel time: 10h 00m vs 11h 00m on route A."


def test_no_travel_ranks_worse_than_severe():
    rec = recommend([summary("A", no_travel=1, low=99), summary("B", severe=60, low=40)])
    assert rec.route_id == "B"
    assert not rec.blocked


def test_all_routes_blocked_still_recommends_and_warns():
    rec = recommend([summary("A", no_travel=5, low=95), summary("B", no_travel=20, low=80)])
    assert rec.route_id == "A"
    assert rec.blocked
    assert rec.reason.startswith("Every route crosses No Travel conditions")


def test_tiny_float_differences_do_not_decide():
    a = summary("A", hours=10, severe=10.00001, low=90)
    b = summary("B", hours=9, severe=10.0, low=90)
    assert recommend([a, b]).route_id == "B"  # severe miles tie at 0.1 mi; B is faster


def test_single_route():
    rec = recommend([summary("A", low=100)])
    assert rec.route_id == "A"
    assert rec.reason == "Only route available."


def test_empty_input_raises():
    with pytest.raises(ValueError):
        recommend([])


def test_reason_also_explains_why_faster_route_lost():
    fast = summary("A", hours=8, no_travel=5, low=95)
    safe = summary("B", hours=10, low=100)
    mid = summary("C", hours=11, low=100)
    rec = recommend([fast, safe, mid])
    assert rec.route_id == "B"
    assert rec.reason == (
        "Shortest travel time: 10h 00m vs 11h 00m on route C. "
        "Fewest No Travel miles: 0.0 mi vs 5.0 mi on route A."
    )

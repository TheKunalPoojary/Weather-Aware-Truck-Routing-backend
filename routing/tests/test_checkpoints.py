from datetime import UTC, datetime, timedelta

import pytest

from routing.domain.checkpoints import (
    build_checkpoints,
    checkpoint_marks,
    cumulative_miles,
    haversine_miles,
)
from routing.domain.models import LatLon, Route
from routing.domain.numeric import interpolate

DEPARTURE = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)


def straight_route(miles: float, duration_hours: float, progress=None) -> Route:
    """An east-west route along the equator, where 1 degree of longitude ~= 69.09 miles."""
    degrees = miles / haversine_miles(0, 0, 0, 1)
    coords = [LatLon(0, 0), LatLon(0, degrees / 2), LatLon(0, degrees)]
    return Route(
        id="A",
        coordinates=coords,
        distance_miles=miles,
        duration_seconds=duration_hours * 3600,
        progress=progress or [],
    )


def test_haversine_known_distance():
    # Chicago to Denver, great-circle ~ 920 miles.
    assert haversine_miles(41.8781, -87.6298, 39.7392, -104.9903) == pytest.approx(920, rel=0.01)


def test_cumulative_miles_starts_at_zero_and_grows():
    cum = cumulative_miles([LatLon(0, 0), LatLon(0, 1), LatLon(0, 2)])
    assert cum[0] == 0
    assert cum[1] == pytest.approx(cum[2] / 2)


@pytest.mark.parametrize(
    "xs, ys, x, expected",
    [
        ([0, 10], [0, 100], 5, 50),
        ([0, 10], [0, 100], -1, 0),  # clamped low
        ([0, 10], [0, 100], 11, 100),  # clamped high
        ([0, 5, 5, 10], [0, 1, 2, 3], 5, 2),  # duplicate x
    ],
)
def test_interpolate(xs, ys, x, expected):
    assert interpolate(xs, ys, x) == pytest.approx(expected)


@pytest.mark.parametrize(
    "total, interval, expected",
    [
        (100, 25, [0, 25, 50, 75, 100]),
        (60, 25, [0, 25, 50, 60]),
        (10, 25, [0, 10]),
        (0, 25, [0]),
    ],
)
def test_checkpoint_marks(total, interval, expected):
    assert checkpoint_marks(total, interval) == expected


def test_checkpoint_marks_rejects_bad_interval():
    with pytest.raises(ValueError):
        checkpoint_marks(100, 0)


def test_checkpoints_spacing_positions_and_eta():
    route = straight_route(miles=100, duration_hours=2)
    cps = build_checkpoints(route, interval_miles=25, departure=DEPARTURE)

    assert [cp.mile for cp in cps] == [0, 25, 50, 75, 100]
    assert [cp.eta for cp in cps] == [DEPARTURE + timedelta(minutes=30 * i) for i in range(5)]
    # Checkpoint positions land the right distance along the line.
    for cp in cps:
        assert haversine_miles(0, 0, cp.position.lat, cp.position.lon) == pytest.approx(
            cp.mile, abs=0.01
        )


def test_segment_miles_are_centered_and_sum_to_route_length():
    route = straight_route(miles=60, duration_hours=1)
    cps = build_checkpoints(route, interval_miles=25, departure=DEPARTURE)

    assert [cp.segment_miles for cp in cps] == [12.5, 25, 17.5, 5]
    assert sum(cp.segment_miles for cp in cps) == pytest.approx(60)


def test_eta_uses_progress_when_available():
    # First half slow (90 min for 50 mi), second half fast (30 min for 50 mi).
    progress = [(0, 0), (50, 90 * 60), (100, 120 * 60)]
    route = straight_route(miles=100, duration_hours=2, progress=progress)
    cps = build_checkpoints(route, interval_miles=25, departure=DEPARTURE)

    minutes = [(cp.eta - DEPARTURE).total_seconds() / 60 for cp in cps]
    assert minutes == pytest.approx([0, 45, 90, 105, 120])


def test_reported_distance_scales_polyline_distance():
    # Polyline is ~100 mi long but the road is reported as 120 mi.
    route = straight_route(miles=100, duration_hours=2)
    route.distance_miles = 120
    cps = build_checkpoints(route, interval_miles=60, departure=DEPARTURE)

    assert [cp.mile for cp in cps] == [0, 60, 120]
    midpoint = cps[1].position
    assert haversine_miles(0, 0, midpoint.lat, midpoint.lon) == pytest.approx(50, abs=0.01)


def test_route_needs_two_points():
    route = Route(id="A", coordinates=[LatLon(0, 0)], distance_miles=0, duration_seconds=0)
    with pytest.raises(ValueError):
        build_checkpoints(route, interval_miles=10, departure=DEPARTURE)

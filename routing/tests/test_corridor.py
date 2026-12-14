import pytest

from routing.domain.checkpoints import haversine_miles
from routing.domain.corridor import corridor_grid
from routing.domain.models import LatLon

# ~280 miles east-west at 40N.
ROUTE = [LatLon(40, -90 + i * 0.1) for i in range(51)]


def min_distance_to_route(p: LatLon) -> float:
    return min(haversine_miles(p.lat, p.lon, q.lat, q.lon) for q in ROUTE)


def test_points_lie_within_buffer_and_on_weather_grid():
    grid = corridor_grid([ROUTE], buffer_miles=30, target_points=200)
    assert grid.points
    for p in grid.points:
        # Allow a little slack: the buffer is checked with flat-earth math.
        assert min_distance_to_route(p) <= 31
        assert round(p.lat * 10) == pytest.approx(p.lat * 10, abs=1e-6)
        assert round(p.lon * 10) == pytest.approx(p.lon * 10, abs=1e-6)


def test_corridor_covers_the_route():
    grid = corridor_grid([ROUTE], buffer_miles=30, target_points=200)
    for q in ROUTE:
        nearest = min(haversine_miles(q.lat, q.lon, p.lat, p.lon) for p in grid.points)
        assert nearest <= grid.step_miles


def test_point_count_stays_near_target_for_long_routes():
    long_route = [LatLon(35 + i * 0.01, -120 + i * 0.05) for i in range(800)]  # ~2,000 mi
    grid = corridor_grid([long_route], buffer_miles=30, target_points=300)
    assert 100 <= len(grid.points) <= 450


def test_overlapping_routes_do_not_duplicate_points():
    grid = corridor_grid([ROUTE, ROUTE], buffer_miles=30, target_points=200)
    assert len(grid.points) == len(set(grid.points))


def test_empty_input():
    assert corridor_grid([], buffer_miles=30, target_points=100).points == []

import math

import pytest

from routing.domain.geometry import detour_via_points, overlap_ratio, simplify
from routing.domain.models import LatLon


def test_simplify_collapses_straight_line():
    coords = [LatLon(0, i / 100) for i in range(101)]
    assert simplify(coords) == [coords[0], coords[-1]]


def test_simplify_keeps_corners():
    coords = [LatLon(0, i / 10) for i in range(11)] + [LatLon(i / 10, 1) for i in range(1, 11)]
    result = simplify(coords)
    assert result == [LatLon(0, 0), LatLon(0, 1), LatLon(1, 1)]


def test_simplify_short_inputs_unchanged():
    assert simplify([LatLon(0, 0)]) == [LatLon(0, 0)]


def test_overlap_ratio():
    a = [LatLon(0, i / 10) for i in range(20)]
    b = [LatLon(5, i / 10) for i in range(20)]
    assert overlap_ratio(a, a) == 1
    assert overlap_ratio(a, b) == 0
    assert overlap_ratio(a, []) == 0


def test_detour_points_are_perpendicular_and_symmetric():
    origin, destination = LatLon(0, 0), LatLon(0, 10)
    left, right = detour_via_points(origin, destination, 0.2)
    assert left.lon == pytest.approx(5)
    assert right.lon == pytest.approx(5)
    assert left.lat == pytest.approx(2)
    assert right.lat == pytest.approx(-2)


def test_detour_points_scale_longitude_by_latitude():
    # North-south trip at 60N: east-west offset in degrees doubles (cos 60 = 0.5).
    left, right = detour_via_points(LatLon(59, 0), LatLon(61, 0), 0.5)
    assert abs(left.lon - right.lon) / 2 == pytest.approx(1 / math.cos(math.radians(60)))


def test_detour_points_same_place():
    assert detour_via_points(LatLon(1, 1), LatLon(1, 1), 0.2) == []

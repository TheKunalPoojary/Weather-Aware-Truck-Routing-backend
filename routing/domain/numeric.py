"""Small numeric helpers shared by the domain modules."""

from bisect import bisect_right
from collections.abc import Sequence


def interpolate(xs: Sequence[float], ys: Sequence[float], x: float) -> float:
    """Piecewise-linear y(x) for ascending xs, clamped to the ends."""
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_right(xs, x) - 1
    span = xs[i + 1] - xs[i]
    if span <= 0:
        return ys[i]
    t = (x - xs[i]) / span
    return ys[i] + t * (ys[i + 1] - ys[i])

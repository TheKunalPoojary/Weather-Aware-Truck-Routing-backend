"""Pick the weather at a checkpoint's ETA from an hourly forecast series.

Values are linearly interpolated between the two surrounding hours, so a truck
arriving at 14:30 gets the midpoint of the 14:00 and 15:00 forecasts.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from .models import WeatherSample
from .numeric import interpolate

# Allow a little slack at the ends of the series (e.g. ETA a few minutes past the last hour).
EDGE_TOLERANCE = timedelta(hours=1)


class ForecastOutOfRange(ValueError):
    pass


def sample_at(
    times: Sequence[datetime], samples: Sequence[WeatherSample], when: datetime
) -> WeatherSample:
    if not times or len(times) != len(samples):
        raise ValueError("times and samples must be non-empty and the same length")
    if when < times[0] - EDGE_TOLERANCE or when > times[-1] + EDGE_TOLERANCE:
        raise ForecastOutOfRange(f"{when.isoformat()} is outside the forecast window")

    xs = [t.timestamp() for t in times]
    x = when.timestamp()
    return WeatherSample(
        wind_mph=interpolate(xs, [s.wind_mph for s in samples], x),
        rain_in_hr=interpolate(xs, [s.rain_in_hr for s in samples], x),
        snow_in_hr=interpolate(xs, [s.snow_in_hr for s in samples], x),
    )

from datetime import UTC, datetime, timedelta

import pytest

from routing.domain.forecast import ForecastOutOfRange, sample_at
from routing.domain.models import WeatherSample

T0 = datetime(2026, 12, 14, 0, 0, tzinfo=UTC)
TIMES = [T0 + timedelta(hours=h) for h in range(3)]
SAMPLES = [
    WeatherSample(wind_mph=10, rain_in_hr=0.0, snow_in_hr=0.0),
    WeatherSample(wind_mph=30, rain_in_hr=0.2, snow_in_hr=1.0),
    WeatherSample(wind_mph=50, rain_in_hr=0.4, snow_in_hr=0.0),
]


def test_exact_hour_returns_that_hour():
    assert sample_at(TIMES, SAMPLES, TIMES[1]) == SAMPLES[1]


def test_interpolates_between_hours():
    result = sample_at(TIMES, SAMPLES, T0 + timedelta(minutes=90))
    assert result.wind_mph == pytest.approx(40)
    assert result.rain_in_hr == pytest.approx(0.3)
    assert result.snow_in_hr == pytest.approx(0.5)


def test_small_overrun_is_clamped():
    assert sample_at(TIMES, SAMPLES, TIMES[-1] + timedelta(minutes=30)) == SAMPLES[-1]


@pytest.mark.parametrize("offset", [timedelta(hours=-2), timedelta(hours=5)])
def test_far_outside_window_raises(offset):
    with pytest.raises(ForecastOutOfRange):
        sample_at(TIMES, SAMPLES, T0 + offset)


def test_mismatched_inputs_raise():
    with pytest.raises(ValueError):
        sample_at(TIMES, SAMPLES[:2], T0)

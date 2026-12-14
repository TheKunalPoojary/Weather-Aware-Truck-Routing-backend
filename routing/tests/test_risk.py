import pytest

from routing.domain.models import RiskLevel as R
from routing.domain.models import WeatherSample
from routing.domain.risk import (
    apply_load_rules,
    assess,
    classify_rain,
    classify_snow,
    classify_wind,
)


@pytest.mark.parametrize(
    "mph, expected",
    [
        (0, R.LOW),
        (24.9, R.LOW),
        (25, R.MODERATE),
        (34.9, R.MODERATE),
        (35, R.HIGH),
        (44.9, R.HIGH),
        (45, R.SEVERE),
        (54.9, R.SEVERE),
        (55, R.NO_TRAVEL),
        (80, R.NO_TRAVEL),
    ],
)
def test_classify_wind(mph, expected):
    assert classify_wind(mph) == expected


@pytest.mark.parametrize(
    "rain, expected",
    [
        (0, R.LOW),
        (0.09, R.LOW),
        (0.10, R.MODERATE),
        (0.24, R.MODERATE),
        (0.25, R.HIGH),
        (0.49, R.HIGH),
        (0.50, R.SEVERE),
        (1.00, R.SEVERE),
        (1.01, R.NO_TRAVEL),
    ],
)
def test_classify_rain(rain, expected):
    assert classify_rain(rain) == expected


@pytest.mark.parametrize(
    "snow, expected",
    [
        (0, R.LOW),
        (0.49, R.LOW),
        (0.5, R.MODERATE),
        (0.99, R.MODERATE),
        (1.0, R.HIGH),
        (1.99, R.HIGH),
        (2.0, R.SEVERE),
        (3.0, R.SEVERE),
        (3.01, R.NO_TRAVEL),
    ],
)
def test_classify_snow(snow, expected):
    assert classify_snow(snow) == expected


@pytest.mark.parametrize(
    "mph, load, expected",
    [
        # >=55 mph: No Travel for any load
        (55, 1_000, R.NO_TRAVEL),
        (60, 80_000, R.NO_TRAVEL),
        # 45-54 mph: No Travel only above 30,000 lb
        (45, 30_000, R.SEVERE),
        (45, 30_001, R.NO_TRAVEL),
        (54.9, 45_000, R.NO_TRAVEL),
        # 35-44 mph: Severe only above 40,000 lb
        (35, 40_000, R.HIGH),
        (35, 40_001, R.SEVERE),
        (44.9, 80_000, R.SEVERE),
        # Below 35 mph: load has no effect
        (34.9, 80_000, R.MODERATE),
        (10, 80_000, R.LOW),
    ],
)
def test_load_rules(mph, load, expected):
    assert apply_load_rules(classify_wind(mph), load) == expected


def test_assess_takes_worst_condition():
    result = assess(WeatherSample(wind_mph=20, rain_in_hr=0.3, snow_in_hr=0.6), load_lbs=10_000)
    assert (result.wind, result.rain, result.snow) == (R.LOW, R.HIGH, R.MODERATE)
    assert result.level == R.HIGH
    assert result.reason == "Rain 0.30 in/hr"


def test_assess_reason_mentions_load_when_it_raised_the_level():
    result = assess(WeatherSample(wind_mph=47, rain_in_hr=0, snow_in_hr=0), load_lbs=35_000)
    assert result.level == R.NO_TRAVEL
    assert result.reason == "Wind 47 mph with 35,000 lb load"


def test_assess_reason_lists_ties():
    result = assess(WeatherSample(wind_mph=40, rain_in_hr=0.3, snow_in_hr=0), load_lbs=10_000)
    assert result.level == R.HIGH
    assert result.reason == "Wind 40 mph, Rain 0.30 in/hr"


def test_assess_calm():
    result = assess(WeatherSample(wind_mph=5, rain_in_hr=0, snow_in_hr=0), load_lbs=80_000)
    assert result.level == R.LOW
    assert result.reason == "Low wind and precipitation"

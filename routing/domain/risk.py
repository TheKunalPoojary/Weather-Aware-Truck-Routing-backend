"""Weather risk classification and load rules.

Thresholds (from the assessment spec):

    Condition  Low        Moderate    High        Severe      No Travel
    Wind       <25 mph    25-34       35-44       45-54       >=55 mph
    Rain       <0.10 in/h 0.10-0.25   0.25-0.50   0.50-1.00   >1.00
    Snow       <0.5 in/h  0.5-1.0     1.0-2.0     2.0-3.0     >3.0

Where the spec's ranges share an edge, the lower bound is inclusive
(rain 0.25 in/hr is High). The Severe upper bound for rain and snow is
inclusive because No Travel starts strictly above 1.00 / 3.0.

Load rules adjust the wind level only:
    >=55 mph                      -> No Travel for any load
    45-54 mph and load >30,000 lb -> No Travel
    35-44 mph and load >40,000 lb -> Severe
"""

from .models import RiskAssessment, RiskLevel, WeatherSample

# Lower bounds (inclusive) of Moderate, High, Severe, No Travel.
WIND_BOUNDS_MPH = (25.0, 35.0, 45.0, 55.0)
# Lower bounds (inclusive) of Moderate, High, Severe; No Travel is strictly above the last.
RAIN_BOUNDS_IN_HR = (0.10, 0.25, 0.50)
RAIN_NO_TRAVEL_ABOVE = 1.00
SNOW_BOUNDS_IN_HR = (0.5, 1.0, 2.0)
SNOW_NO_TRAVEL_ABOVE = 3.0

LOAD_NO_TRAVEL_LBS = 30_000  # with 45-54 mph wind
LOAD_SEVERE_LBS = 40_000  # with 35-44 mph wind


def _level_from_lower_bounds(value: float, bounds: tuple[float, ...]) -> RiskLevel:
    level = RiskLevel.LOW
    for i, bound in enumerate(bounds, start=1):
        if value >= bound:
            level = RiskLevel(i)
    return level


def classify_wind(mph: float) -> RiskLevel:
    return _level_from_lower_bounds(mph, WIND_BOUNDS_MPH)


def classify_rain(in_per_hr: float) -> RiskLevel:
    if in_per_hr > RAIN_NO_TRAVEL_ABOVE:
        return RiskLevel.NO_TRAVEL
    return _level_from_lower_bounds(in_per_hr, RAIN_BOUNDS_IN_HR)


def classify_snow(in_per_hr: float) -> RiskLevel:
    if in_per_hr > SNOW_NO_TRAVEL_ABOVE:
        return RiskLevel.NO_TRAVEL
    return _level_from_lower_bounds(in_per_hr, SNOW_BOUNDS_IN_HR)


def apply_load_rules(wind_level: RiskLevel, load_lbs: int) -> RiskLevel:
    """Raise the wind level for heavy loads. Never lowers it."""
    if wind_level == RiskLevel.SEVERE and load_lbs > LOAD_NO_TRAVEL_LBS:
        return RiskLevel.NO_TRAVEL
    if wind_level == RiskLevel.HIGH and load_lbs > LOAD_SEVERE_LBS:
        return RiskLevel.SEVERE
    return wind_level


def assess(sample: WeatherSample, load_lbs: int) -> RiskAssessment:
    """Classify one checkpoint: worst of wind (after load rules), rain and snow."""
    base_wind = classify_wind(sample.wind_mph)
    wind = apply_load_rules(base_wind, load_lbs)
    rain = classify_rain(sample.rain_in_hr)
    snow = classify_snow(sample.snow_in_hr)
    level = max(wind, rain, snow)
    return RiskAssessment(
        level=level,
        wind=wind,
        rain=rain,
        snow=snow,
        reason=_reason(sample, load_lbs, level, wind, base_wind, rain, snow),
    )


def _reason(
    sample: WeatherSample,
    load_lbs: int,
    level: RiskLevel,
    wind: RiskLevel,
    base_wind: RiskLevel,
    rain: RiskLevel,
    snow: RiskLevel,
) -> str:
    if level == RiskLevel.LOW:
        return "Low wind and precipitation"
    factors = []
    if wind == level:
        text = f"Wind {sample.wind_mph:.0f} mph"
        if wind > base_wind:
            text += f" with {load_lbs:,} lb load"
        factors.append(text)
    if rain == level:
        factors.append(f"Rain {sample.rain_in_hr:.2f} in/hr")
    if snow == level:
        factors.append(f"Snow {sample.snow_in_hr:.1f} in/hr")
    return ", ".join(factors)

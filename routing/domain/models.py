"""Plain data types shared by the domain and service layers (no I/O, no Django)."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum


class RiskLevel(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return self.name.replace("_", " ").title()


@dataclass(frozen=True)
class LatLon:
    lat: float
    lon: float


@dataclass(frozen=True)
class WeatherSample:
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float


@dataclass(frozen=True)
class RiskAssessment:
    level: RiskLevel
    wind: RiskLevel
    rain: RiskLevel
    snow: RiskLevel
    reason: str


@dataclass
class Route:
    id: str
    coordinates: list[LatLon]
    distance_miles: float
    duration_seconds: float
    # Cumulative (distance_miles, elapsed_seconds) pairs along the polyline,
    # used to interpolate ETAs at checkpoints.
    progress: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class Checkpoint:
    position: LatLon
    mile: float
    segment_miles: float
    eta: datetime
    weather: WeatherSample | None = None
    risk: RiskAssessment | None = None

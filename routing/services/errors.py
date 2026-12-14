class ExternalServiceError(Exception):
    """An upstream API (routing, weather, geocoding) failed or returned unusable data."""

    def __init__(self, service: str, message: str):
        super().__init__(f"{service}: {message}")
        self.service = service


class NoRouteFound(Exception):
    """The routing provider found no drivable route between the points."""

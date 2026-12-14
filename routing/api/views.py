"""HTTP layer. Views validate input, call services, and map failures to HTTP errors.

The services are async (many concurrent upstream calls); DRF views are sync, so
each view runs its service with `async_to_sync`. The app is served over WSGI.
"""

import logging

from asgiref.sync import async_to_sync
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from routing.domain.forecast import ForecastOutOfRange
from routing.domain.models import LatLon
from routing.services.errors import ExternalServiceError, NoRouteFound
from routing.services.geocode import autosuggest
from routing.services.heatmap import PlanNotFound, build_heatmap
from routing.services.http import make_client
from routing.services.planner import PlanInput, build_plan

from .serializers import GeocodeQuerySerializer, HeatmapQuerySerializer, PlanRequestSerializer

logger = logging.getLogger(__name__)

FORECAST_RANGE_MESSAGE = (
    "The trip runs past the end of the weather forecast. Pick an earlier departure."
)


@api_view(["GET"])
def health(request: Request) -> Response:
    return Response({"status": "ok"})


@api_view(["POST"])
def plan(request: Request) -> Response:
    serializer = PlanRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    inp = PlanInput(
        origin=LatLon(data["origin"]["lat"], data["origin"]["lon"]),
        destination=LatLon(data["destination"]["lat"], data["destination"]["lon"]),
        departure=data["departure"],
        load_lbs=data["load_lbs"],
        interval_miles=data["interval_miles"],
    )
    try:
        return Response(async_to_sync(build_plan)(inp))
    except NoRouteFound as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
    except ForecastOutOfRange:
        return Response(
            {"detail": FORECAST_RANGE_MESSAGE},
            status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    except ExternalServiceError as exc:
        logger.warning("Plan failed: %s", exc)
        return Response(
            {"detail": f"{exc.service} is unavailable. Please try again shortly."},
            status=status.HTTP_502_BAD_GATEWAY,
        )


@api_view(["GET"])
def heatmap(request: Request) -> Response:
    serializer = HeatmapQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    try:
        return Response(async_to_sync(build_heatmap)(serializer.validated_data["plan_id"]))
    except PlanNotFound:
        return Response(
            {"detail": "This plan has expired. Find routes again to load the heatmap."},
            status=status.HTTP_404_NOT_FOUND,
        )
    except ForecastOutOfRange:
        return Response(
            {"detail": FORECAST_RANGE_MESSAGE}, status=status.HTTP_422_UNPROCESSABLE_ENTITY
        )
    except ExternalServiceError as exc:
        logger.warning("Heatmap failed: %s", exc)
        return Response(
            {"detail": f"{exc.service} is unavailable. Please try again shortly."},
            status=status.HTTP_502_BAD_GATEWAY,
        )


@api_view(["GET"])
def geocode(request: Request) -> Response:
    serializer = GeocodeQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)

    async def run() -> list[dict]:
        async with make_client() as client:
            return await autosuggest(client, serializer.validated_data["q"])

    try:
        return Response({"results": async_to_sync(run)()})
    except ExternalServiceError as exc:
        logger.warning("Geocode failed: %s", exc)
        return Response(
            {"detail": "Place search is unavailable. Please try again shortly."},
            status=status.HTTP_502_BAD_GATEWAY,
        )

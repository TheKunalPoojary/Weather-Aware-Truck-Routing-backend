from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

SAMPLING_INTERVALS_MILES = (10, 25, 50)
MAX_FORECAST_DAYS = 14
MAX_LOAD_LBS = 80_000


class PointSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, max_length=200)


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=200, trim_whitespace=True)


class HeatmapQuerySerializer(serializers.Serializer):
    plan_id = serializers.RegexField(r"^[0-9a-f]{32}$")


class PlanRequestSerializer(serializers.Serializer):
    origin = PointSerializer()
    destination = PointSerializer()
    departure = serializers.DateTimeField()
    load_lbs = serializers.IntegerField(min_value=1, max_value=MAX_LOAD_LBS)
    interval_miles = serializers.ChoiceField(choices=SAMPLING_INTERVALS_MILES, default=25)

    def validate_departure(self, value):
        now = timezone.now()
        # Small grace window so "now" submitted from the browser is not rejected.
        if value < now - timedelta(minutes=15):
            raise serializers.ValidationError("Departure cannot be in the past.")
        if value > now + timedelta(days=MAX_FORECAST_DAYS):
            raise serializers.ValidationError(
                f"Departure must be within {MAX_FORECAST_DAYS} days (forecast horizon)."
            )
        return value

    def validate(self, attrs):
        o, d = attrs["origin"], attrs["destination"]
        if (o["lat"], o["lon"]) == (d["lat"], d["lon"]):
            raise serializers.ValidationError("Origin and destination must differ.")
        return attrs

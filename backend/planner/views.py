from __future__ import annotations

import logging
import time
from datetime import datetime

from rest_framework import serializers
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from .services.http import UpstreamError
from .services.planner import MAX_HEATMAP_POINTS, heatmap, plan_trip, search_places
from .services.routing import is_finite_point

log = logging.getLogger(__name__)

MAX_LOAD_LBS = 120_000
MAX_DEPARTURE_AHEAD_S = 7 * 86400
MAX_DEPARTURE_BEHIND_S = 2 * 3600


class PlanThrottle(AnonRateThrottle):
    scope = "plan"


class PointSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lon = serializers.FloatField(min_value=-180, max_value=180)
    label = serializers.CharField(required=False, allow_blank=True, max_length=300)


class PlanSerializer(serializers.Serializer):
    origin = PointSerializer()
    destination = PointSerializer()
    departure = serializers.DateTimeField()
    load_lbs = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LBS)
    interval_mi = serializers.ChoiceField(choices=[10, 25, 50], default=25)
    hos = serializers.BooleanField(default=True)

    def validate_departure(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise serializers.ValidationError("Departure must include a timezone offset.")
        ts = value.timestamp()
        now = time.time()
        if ts < now - MAX_DEPARTURE_BEHIND_S:
            raise serializers.ValidationError("Departure cannot be in the past.")
        if ts > now + MAX_DEPARTURE_AHEAD_S:
            raise serializers.ValidationError("Departure must be within the next 7 days (forecast range).")
        return value


class HeatmapSerializer(serializers.Serializer):
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=1, max_length=MAX_HEATMAP_POINTS,
    )
    departure = serializers.DateTimeField()
    load_lbs = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LBS)

    def validate_points(self, value):
        pts = [(p[0], p[1]) for p in value]
        if not all(is_finite_point(p) for p in pts):
            raise serializers.ValidationError("Points must be [lon, lat] pairs.")
        return pts


def _upstream(exc: UpstreamError) -> Response:
    return Response({"error": f"{exc.service.capitalize()} service problem: {exc.message}",
                     "service": exc.service}, status=502)


@api_view(["GET"])
def health(request):
    return Response({"ok": True})


@api_view(["GET"])
def geocode(request):
    q = (request.query_params.get("q") or "").strip()
    if len(q) < 2:
        return Response({"results": []})
    if len(q) > 200:
        return Response({"error": "Query too long."}, status=400)
    try:
        return Response({"results": search_places(q)})
    except UpstreamError as exc:
        return _upstream(exc)


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def plan(request):
    s = PlanSerializer(data=request.data)
    if not s.is_valid():
        return Response({"error": "Invalid input.", "fields": s.errors}, status=400)
    d = s.validated_data
    started = time.monotonic()
    try:
        result = plan_trip(
            origin=(d["origin"]["lon"], d["origin"]["lat"]),
            destination=(d["destination"]["lon"], d["destination"]["lat"]),
            departure_ts=d["departure"].timestamp(),
            load_lbs=d["load_lbs"],
            interval_mi=int(d["interval_mi"]),
            hos_enabled=d["hos"],
        )
    except UpstreamError as exc:
        log.warning("plan failed after %.1fs: %s", time.monotonic() - started, exc)
        return _upstream(exc)
    log.info("plan ok in %.1fs (%d routes)", time.monotonic() - started, len(result["routes"]))
    return Response(result)


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def heatmap_view(request):
    s = HeatmapSerializer(data=request.data)
    if not s.is_valid():
        return Response({"error": "Invalid input.", "fields": s.errors}, status=400)
    d = s.validated_data
    try:
        return Response(heatmap(d["points"], d["departure"].timestamp(), d["load_lbs"]))
    except UpstreamError as exc:
        return _upstream(exc)

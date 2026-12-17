from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime

from django.conf import settings
from django.core.cache import cache
from rest_framework import serializers
from rest_framework.decorators import api_view, throttle_classes
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle

from .services import weather
from .services.http import UpstreamError
from .services.planner import (MAX_HEATMAP_POINTS, fetch_weather, heatmap, heatmap_hours, plan_trip,
                               prepare, score, search_places)
from .services.routing import is_finite_point

log = logging.getLogger(__name__)

MAX_LOAD_LBS = 120_000
MAX_DEPARTURE_AHEAD_S = 7 * 86400
MAX_DEPARTURE_BEHIND_S = 2 * 3600
PREPARED_TTL_S = 3600


def weather_source() -> str:
    # Mock providers are offline, so the server always "fetches" in mock mode.
    return "server" if settings.PROVIDERS == "mock" else settings.WEATHER_SOURCE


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

    def plan_args(self) -> dict:
        d = self.validated_data
        return {
            "origin": (d["origin"]["lon"], d["origin"]["lat"]),
            "destination": (d["destination"]["lon"], d["destination"]["lat"]),
            "departure_ts": d["departure"].timestamp(),
            "load_lbs": d["load_lbs"],
            "interval_mi": int(d["interval_mi"]),
            "hos_enabled": d["hos"],
        }


class ScoreSerializer(serializers.Serializer):
    plan_id = serializers.UUIDField()
    forecasts = serializers.ListField(child=serializers.DictField(), required=False, max_length=2000)


class HeatmapSerializer(serializers.Serializer):
    points = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2),
        min_length=1, max_length=MAX_HEATMAP_POINTS,
    )
    departure = serializers.DateTimeField()
    load_lbs = serializers.FloatField(min_value=0, max_value=MAX_LOAD_LBS)
    forecasts = serializers.ListField(child=serializers.DictField(), required=False, max_length=MAX_HEATMAP_POINTS)

    def validate_points(self, value):
        pts = [(p[0], p[1]) for p in value]
        if not all(is_finite_point(p) for p in pts):
            raise serializers.ValidationError("Points must be [lon, lat] pairs.")
        return pts


def _invalid(s: serializers.Serializer) -> Response:
    return Response({"error": "Invalid input.", "fields": s.errors}, status=400)


def _upstream(exc: UpstreamError) -> Response:
    return Response({"error": f"{exc.service.capitalize()} service problem: {exc.message}",
                     "service": exc.service}, status=502)


def _fetch_params(start_ts: float, end_ts: float) -> dict:
    past_days, forecast_days = weather.window_days(start_ts, end_ts)
    return {"past_days": past_days, "forecast_days": forecast_days}


def _with_heatmap_fetch(result: dict) -> dict:
    """Tell the browser how to fetch heatmap forecasts when it does the fetching."""
    hours = heatmap_hours(result["meta"]["departure"])
    result["meta"]["weather_source"] = weather_source()
    result["meta"]["heatmap_fetch"] = _fetch_params(hours[0], hours[-1])
    return result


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
    """One-shot planning with server-side weather."""
    s = PlanSerializer(data=request.data)
    if not s.is_valid():
        return _invalid(s)
    started = time.monotonic()
    try:
        result = plan_trip(**s.plan_args())
    except UpstreamError as exc:
        log.warning("plan failed after %.1fs: %s", time.monotonic() - started, exc)
        return _upstream(exc)
    log.info("plan ok in %.1fs", time.monotonic() - started)
    return Response(_with_heatmap_fetch(result))


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def plan_prepare(request):
    """Step 1: routes, checkpoints and ETAs. Returns which forecasts are needed."""
    s = PlanSerializer(data=request.data)
    if not s.is_valid():
        return _invalid(s)
    try:
        prep = prepare(**s.plan_args())
        fetch = _fetch_params(prep.departure_ts, prep.last_eta)
    except UpstreamError as exc:
        return _upstream(exc)
    plan_id = str(uuid.uuid4())
    cache.set(f"plan:{plan_id}", prep, timeout=PREPARED_TTL_S)
    return Response({
        "plan_id": plan_id,
        "weather_source": weather_source(),
        "weather_fetch": {"points": [list(p) for p in prep.weather_points], **fetch},
    })


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def plan_score(request):
    """Step 2: score a prepared plan with browser-fetched forecasts (or fetch them here)."""
    s = ScoreSerializer(data=request.data)
    if not s.is_valid():
        return _invalid(s)
    prep = cache.get(f"plan:{s.validated_data['plan_id']}")
    if prep is None:
        return Response({"error": "This plan expired. Please plan the trip again."}, status=410)
    started = time.monotonic()
    try:
        forecasts = s.validated_data.get("forecasts")
        if forecasts is not None:
            series = weather.parse_client(prep.weather_points, forecasts)
        else:
            series = fetch_weather(prep)
        result = score(prep, series)
    except UpstreamError as exc:
        log.warning("score failed after %.1fs: %s", time.monotonic() - started, exc)
        return _upstream(exc)
    log.info("score ok in %.1fs", time.monotonic() - started)
    return Response(_with_heatmap_fetch(result))


@api_view(["POST"])
@throttle_classes([PlanThrottle])
def heatmap_view(request):
    s = HeatmapSerializer(data=request.data)
    if not s.is_valid():
        return _invalid(s)
    d = s.validated_data
    try:
        series = weather.parse_client(d["points"], d["forecasts"]) if "forecasts" in d else None
        return Response(heatmap(d["points"], d["departure"].timestamp(), d["load_lbs"], series))
    except UpstreamError as exc:
        return _upstream(exc)

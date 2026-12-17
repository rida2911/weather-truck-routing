"""Hourly forecasts from Open-Meteo (no API key), with caching and interpolation."""
from __future__ import annotations

import bisect
import hashlib
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from .http import UpstreamError, get_json

HOURLY_VARS = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall,temperature_2m"
BATCH = 50              # locations per request (keeps URLs short)
GRID_DEG = 0.1          # points within ~10 km share one forecast (keeps API usage low)
MM_PER_IN = 25.4
CM_PER_IN = 2.54
MAX_FORECAST_DAYS = 16


@dataclass
class Series:
    """Hourly series for one location. Times are unix seconds (UTC)."""

    times: list[int]
    wind_mph: list[float]
    gust_mph: list[float]
    rain_in: list[float]          # rain + showers, inches during the preceding hour
    snow_in: list[float]          # snowfall, inches during the preceding hour
    temp_f: list[float]
    utc_offset_s: int = 0
    tz_abbr: str = "UTC"
    tz_name: str = ""             # IANA zone, e.g. "America/Chicago"

    def at(self, ts: float) -> dict | None:
        """Linear interpolation at a unix time; None if outside the forecast range."""
        if not self.times or ts < self.times[0] - 1800 or ts > self.times[-1] + 1800:
            return None
        i = bisect.bisect_right(self.times, ts) - 1
        i = min(max(i, 0), len(self.times) - 2) if len(self.times) > 1 else 0
        if len(self.times) == 1:
            t = 0.0
        else:
            span = self.times[i + 1] - self.times[i]
            t = min(max((ts - self.times[i]) / span, 0.0), 1.0)

        def lerp(arr: list[float]) -> float:
            if len(arr) == 1:
                return arr[0]
            return arr[i] + (arr[i + 1] - arr[i]) * t

        return {
            "wind_mph": lerp(self.wind_mph),
            "gust_mph": lerp(self.gust_mph),
            "rain_in_hr": lerp(self.rain_in),
            "snow_in_hr": lerp(self.snow_in),
            "temp_f": lerp(self.temp_f),
        }

    def hour_index(self, ts: int) -> int | None:
        i = bisect.bisect_left(self.times, ts)
        if i < len(self.times) and self.times[i] == ts:
            return i
        return None


def grid_key(lon: float, lat: float) -> tuple[float, float]:
    return (round(round(lon / GRID_DEG) * GRID_DEG, 4), round(round(lat / GRID_DEG) * GRID_DEG, 4))


def _num(v) -> float:
    return 0.0 if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def _parse(loc: dict) -> Series:
    h = loc.get("hourly") or {}
    times = [int(t) for t in h.get("time", [])]
    n = len(times)

    def col(name: str) -> list[float]:
        vals = h.get(name) or [None] * n
        return [_num(v) for v in vals]

    rain = [(r + s) / MM_PER_IN for r, s in zip(col("rain"), col("showers"))]
    return Series(
        times=times,
        wind_mph=col("wind_speed_10m"),
        gust_mph=col("wind_gusts_10m"),
        rain_in=rain,
        snow_in=[v / CM_PER_IN for v in col("snowfall")],
        temp_f=col("temperature_2m"),
        utc_offset_s=int(loc.get("utc_offset_seconds") or 0),
        tz_abbr=loc.get("timezone_abbreviation") or "UTC",
        tz_name=loc.get("timezone") or "",
    )


def window_days(start_ts: float, end_ts: float) -> tuple[int, int]:
    """(past_days, forecast_days) needed to cover [start_ts, end_ts]."""
    now = time.time()
    if end_ts > now + MAX_FORECAST_DAYS * 86400:
        raise UpstreamError("weather", "trip extends beyond the 16-day forecast horizon")
    past_days = 1 if start_ts < now - 3600 else 0
    if start_ts < now - 2 * 86400:
        raise UpstreamError("weather", "departure is too far in the past for forecast data")
    # +1 day: forecast_days counts from local midnight today at each location.
    forecast_days = min(MAX_FORECAST_DAYS, max(1, math.ceil((end_ts - now) / 86400) + 1))
    return past_days, forecast_days


def _fetch_batch(keys: list[tuple[float, float]], past_days: int, forecast_days: int) -> list[Series]:
    params = {
        "latitude": ",".join(f"{lat:.4f}" for _, lat in keys),
        "longitude": ",".join(f"{lon:.4f}" for lon, _ in keys),
        **request_params(past_days, forecast_days),
    }
    if settings.OPEN_METEO_API_KEY:  # optional commercial plan (customer-api host)
        params["apikey"] = settings.OPEN_METEO_API_KEY
    data = get_json("weather", settings.OPEN_METEO_URL, params=params, timeout=30)
    if isinstance(data, dict) and data.get("error"):
        raise UpstreamError("weather", str(data.get("reason", "unknown error")))
    locs = data if isinstance(data, list) else [data]
    if len(locs) != len(keys):
        raise UpstreamError("weather", "unexpected number of locations in response")
    return [_parse(loc) for loc in locs]


def _cache_key(key: tuple[float, float], past_days: int, forecast_days: int) -> str:
    raw = f"wx:{key[0]}:{key[1]}:{past_days}:{forecast_days}:{int(time.time() // 1800)}"
    return hashlib.sha1(raw.encode()).hexdigest()


def forecasts(points: list[tuple[float, float]], start_ts: float, end_ts: float) -> dict:
    """Hourly series for each (lon, lat) point, keyed by its grid key."""
    past_days, forecast_days = window_days(start_ts, end_ts)
    keys = list(dict.fromkeys(grid_key(lon, lat) for lon, lat in points))
    out: dict[tuple[float, float], Series] = {}
    missing: list[tuple[float, float]] = []
    for k in keys:
        hit = cache.get(_cache_key(k, past_days, forecast_days))
        if hit is not None:
            out[k] = hit
        else:
            missing.append(k)
    chunks = [missing[i:i + BATCH] for i in range(0, len(missing), BATCH)]
    if chunks:
        with ThreadPoolExecutor(max_workers=min(4, len(chunks))) as pool:
            results = list(pool.map(lambda c: _fetch_batch(c, past_days, forecast_days), chunks))
        for chunk, series_list in zip(chunks, results):
            for k, series in zip(chunk, series_list):
                out[k] = series
                cache.set(_cache_key(k, past_days, forecast_days), series, timeout=1800)
    return out


MAX_CLIENT_HOURS = 24 * (MAX_FORECAST_DAYS + 2)


def parse_client(points: list[tuple[float, float]], data: list) -> dict:
    """Series from Open-Meteo responses that the browser fetched (same request parameters,
    one location object per point, in the same order)."""
    if not isinstance(data, list) or len(data) != len(points):
        raise UpstreamError("weather", "forecast data does not match the requested points")
    out = {}
    for key, loc in zip(points, data):
        if not isinstance(loc, dict) or not isinstance(loc.get("hourly"), dict):
            raise UpstreamError("weather", "malformed forecast data")
        times = loc["hourly"].get("time") or []
        if not times or len(times) > MAX_CLIENT_HOURS:
            raise UpstreamError("weather", "malformed forecast data")
        out[grid_key(*key)] = _parse(loc)
    return out


def request_params(past_days: int, forecast_days: int) -> dict:
    """Query parameters (besides latitude/longitude) shared with the browser."""
    return {
        "hourly": HOURLY_VARS, "wind_speed_unit": "mph", "temperature_unit": "fahrenheit",
        "timezone": "auto", "timeformat": "unixtime",
        "past_days": past_days, "forecast_days": forecast_days,
    }

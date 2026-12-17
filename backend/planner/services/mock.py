"""Deterministic offline providers (PROVIDERS=mock).

Used by the test suite and for offline demos. Responses are clearly flagged as demo
data in the API (meta.mock = true) and in the UI. Never used in production mode.
"""
from __future__ import annotations

import hashlib
import math
import time

from django.conf import settings

from .geo import M_PER_MILE, LonLat, TimedPolyline, haversine_m
from .routing import RouteOption
from .weather import Series, grid_key

CITIES = {
    "dallas, tx": (-96.797, 32.7767), "chicago, il": (-87.6298, 41.8781),
    "denver, co": (-104.9903, 39.7392), "kansas city, mo": (-94.5786, 39.0997),
    "atlanta, ga": (-84.388, 33.749), "nashville, tn": (-86.7816, 36.1627),
    "oklahoma city, ok": (-97.5164, 35.4676), "st. louis, mo": (-90.1994, 38.627),
    "memphis, tn": (-90.049, 35.1495), "houston, tx": (-95.3698, 29.7604),
    "phoenix, az": (-112.074, 33.4484), "salt lake city, ut": (-111.891, 40.7608),
    "minneapolis, mn": (-93.265, 44.9778), "omaha, ne": (-95.9345, 41.2565),
    "indianapolis, in": (-86.1581, 39.7684), "columbus, oh": (-82.9988, 39.9612),
    "albuquerque, nm": (-106.6504, 35.0844), "amarillo, tx": (-101.8313, 35.222),
    "los angeles, ca": (-118.2437, 34.0522), "seattle, wa": (-122.3321, 47.6062),
    "new york, ny": (-74.006, 40.7128), "laredo, tx": (-99.5075, 27.5306),
}


def geocode(q: str, limit: int = 6) -> list[dict]:
    ql = q.strip().lower()
    hits = [(name, ll) for name, ll in CITIES.items() if name.startswith(ql) or ql in name]
    if not hits:
        h = int(hashlib.md5(ql.encode()).hexdigest(), 16)
        hits = [(q.strip(), (-120 + (h % 4500) / 100.0, 30 + ((h // 4500) % 1500) / 100.0))]
    return [{"label": n.title() if n in CITIES else n, "lon": ll[0], "lat": ll[1]} for n, ll in hits[:limit]]


def route_options(origin: LonLat, destination: LonLat, wanted: int = 3) -> list[RouteOption]:
    dist = haversine_m(origin, destination)
    n = max(30, int(dist / 1600))
    variants = [(0.0, 61.0, "I-Main"), (0.10, 58.0, "US-North"), (-0.14, 56.0, "US-South")]
    dx, dy = destination[0] - origin[0], destination[1] - origin[1]
    norm = math.hypot(dx, dy) or 1.0
    px, py = -dy / norm, dx / norm
    span = norm
    options = []
    for bend, mph, name in variants[:wanted]:
        coords = []
        for i in range(n + 1):
            t = i / n
            off = bend * span * math.sin(math.pi * t) + 0.01 * span * math.sin(9 * math.pi * t)
            coords.append((origin[0] + dx * t + px * off, origin[1] + dy * t + py * off))
        line = TimedPolyline.build(coords, None, mph * M_PER_MILE / 3600)
        options.append(RouteOption(line=line, summary=name, source="mock"))
    options.sort(key=lambda o: o.line.driving_s)
    return options


def _storm(lon: float, lat: float, ts: float) -> tuple[float, float, float]:
    """A storm that drifts east over time. Returns (wind mph, rain in/hr, snow in/hr)."""
    hours = (ts - settings.MOCK_EPOCH) / 3600.0
    c_lon = -101.0 + 0.55 * hours
    c_lat = 37.0 + 2.5 * math.sin(hours / 10.0)
    d = haversine_m((lon, lat), (c_lon, c_lat)) / 1000.0
    g = math.exp(-(d / 260.0) ** 2)
    wind = 8 + 52 * g + 4 * math.sin(lon * 1.7 + hours / 3)
    precip = 1.05 * g ** 1.4
    snow = precip * 3.2 if lat > 39.5 else 0.0
    rain = 0.0 if lat > 39.5 else precip
    return max(wind, 0.0), rain, snow


def forecasts(points: list[LonLat], start_ts: float, end_ts: float) -> dict:
    t0 = int(min(start_ts, time.time()) // 3600 * 3600) - 3600
    t1 = int(end_ts // 3600 * 3600) + 7200
    times = list(range(t0, t1 + 1, 3600))
    out = {}
    for lon, lat in points:
        k = grid_key(lon, lat)
        if k in out:
            continue
        rows = [_storm(k[0], k[1], t) for t in times]
        out[k] = Series(
            times=times,
            wind_mph=[r[0] for r in rows],
            gust_mph=[r[0] * 1.35 for r in rows],
            rain_in=[r[1] for r in rows],
            snow_in=[r[2] for r in rows],
            temp_f=[28.0 if lat > 39.5 else 52.0 for _ in rows],
            utc_offset_s=-6 * 3600,
            tz_abbr="CST",
            tz_name="America/Chicago",
        )
    return out

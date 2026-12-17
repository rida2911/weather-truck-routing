"""Route options from OSRM (open source routing machine, public demo server by default).

OSRM returns at most a few alternatives, and often only one on long trips. To always
offer three meaningfully different options, extra candidates are built by routing
through a "via" point offset to either side of the fastest route, and near-duplicates
are dropped.
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from django.conf import settings

from .geo import M_PER_MILE, LonLat, PointIndex, TimedPolyline, bearing_deg, destination_point, haversine_m
from .http import UpstreamError, get_json

DUPLICATE_OVERLAP = 0.80     # >80% of a candidate within 1.5 km of a kept route -> duplicate
OVERLAP_RADIUS_M = 1500
MAX_DETOUR_RATIO = 1.6       # drop candidates much slower than the fastest route


@dataclass
class RouteOption:
    line: TimedPolyline
    summary: str              # e.g. "I 40, I 44"
    source: str               # "osrm" | "osrm-via" | "mock"


def _osrm(coords: list[LonLat], alternatives: int) -> list[dict]:
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in coords)
    url = f"{settings.OSRM_URL.rstrip('/')}/route/v1/driving/{path}"
    params = {
        "alternatives": str(alternatives) if alternatives else "false",
        "overview": "full",
        "geometries": "geojson",
        "annotations": "duration",
        # OSRM only fills leg summaries (main road names) when steps are requested.
        "steps": "true",
    }
    data = get_json("routing", url, params=params, timeout=25)
    if data.get("code") != "Ok":
        raise UpstreamError("routing", data.get("message") or data.get("code") or "no route found")
    return data.get("routes", [])


def _to_option(route: dict, source: str) -> RouteOption:
    coords = [(float(c[0]), float(c[1])) for c in route["geometry"]["coordinates"]]
    durations: list[float] = []
    for leg in route.get("legs", []):
        durations.extend(float(d) for d in (leg.get("annotation") or {}).get("duration", []))
    names = [leg.get("summary", "") for leg in route.get("legs", [])]
    summary = ", ".join(dict.fromkeys(p.strip() for n in names for p in n.split(",") if p.strip()))
    line = TimedPolyline.build(coords, durations or None, settings.TRUCK_MAX_MPH * M_PER_MILE / 3600)
    return RouteOption(line=line, summary=summary, source=source)


def overlap_ratio(candidate: TimedPolyline, index: PointIndex) -> float:
    samples = candidate.resample(max(candidate.length_m / 200, 500))
    return sum(1 for p in samples if index.near(p)) / len(samples)


def _is_duplicate(candidate: RouteOption, kept: list[RouteOption]) -> bool:
    for other in kept:
        index = PointIndex(other.line.resample(400), OVERLAP_RADIUS_M)
        if overlap_ratio(candidate.line, index) >= DUPLICATE_OVERLAP:
            return True
    return False


def via_points(base: TimedPolyline, origin: LonLat, destination: LonLat) -> list[LonLat]:
    """Points offset to the left/right of the fastest route, used to force alternatives."""
    crow = haversine_m(origin, destination)
    offset = min(max(0.15 * crow, 15 * M_PER_MILE), 120 * M_PER_MILE)
    points: list[LonLat] = []
    # Both sides at the midpoint first, then one more candidate per side further along.
    for frac, side in ((0.5, 90), (0.5, -90), (0.35, 90), (0.65, -90)):
        anchor, _ = base.at_distance(base.length_m * frac)
        ahead, _ = base.at_distance(min(base.length_m, base.length_m * frac + 5000))
        behind, _ = base.at_distance(max(0.0, base.length_m * frac - 5000))
        points.append(destination_point(anchor, bearing_deg(behind, ahead) + side, offset))
    return points


def route_options(origin: LonLat, destination: LonLat, wanted: int = 3) -> list[RouteOption]:
    if haversine_m(origin, destination) < 1000:
        raise UpstreamError("routing", "origin and destination are too close together")
    raw = _osrm([origin, destination], alternatives=wanted)
    if not raw:
        raise UpstreamError("routing", "no route found between these places")
    options: list[RouteOption] = []
    for r in raw:
        opt = _to_option(r, "osrm")
        if not _is_duplicate(opt, options):
            options.append(opt)

    if len(options) < wanted:
        fastest = min(o.line.driving_s for o in options)
        vias = via_points(options[0].line, origin, destination)

        def fetch(via: LonLat) -> RouteOption | None:
            try:
                res = _osrm([origin, via, destination], alternatives=0)
            except UpstreamError:
                return None
            return _to_option(res[0], "osrm-via") if res else None

        with ThreadPoolExecutor(max_workers=4) as pool:
            candidates = list(pool.map(fetch, vias))
        for cand in candidates:
            if len(options) >= wanted:
                break
            if cand is None or cand.line.driving_s > fastest * MAX_DETOUR_RATIO:
                continue
            if not _is_duplicate(cand, options):
                options.append(cand)

    options.sort(key=lambda o: o.line.driving_s)
    return options[:wanted]


def crow_miles(a: LonLat, b: LonLat) -> float:
    return haversine_m(a, b) / M_PER_MILE


def is_finite_point(p: LonLat) -> bool:
    return all(math.isfinite(v) for v in p) and -180 <= p[0] <= 180 and -90 <= p[1] <= 90

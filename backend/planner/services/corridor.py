"""Grid of sample points covering the corridor around the route options (for the heatmap)."""
from __future__ import annotations

import math

from .geo import M_PER_MILE, LonLat, PointIndex, TimedPolyline

DEFAULT_MAX_POINTS = 180


def corridor_radius_miles(lines: list[TimedPolyline]) -> float:
    longest = max(line.length_m for line in lines) / M_PER_MILE
    return min(max(0.08 * longest, 20.0), 60.0)


def corridor_grid(lines: list[TimedPolyline], max_points: int = DEFAULT_MAX_POINTS) -> tuple[list[LonLat], float]:
    """Return (grid points, spacing in miles) inside the corridor around all routes.

    Spacing grows until the point count fits ``max_points`` so long trips stay fast
    (and within the weather API's rate limits), while short trips get a finer grid.
    """
    radius_mi = corridor_radius_miles(lines)
    samples = [p for line in lines for p in line.resample(3 * M_PER_MILE)]
    index = PointIndex(samples, radius_mi * M_PER_MILE)

    lons = [p[0] for p in samples]
    lats = [p[1] for p in samples]
    mid_lat = (min(lats) + max(lats)) / 2
    pad_lat = radius_mi / 69.0
    pad_lon = radius_mi / (69.0 * max(math.cos(math.radians(mid_lat)), 0.2))
    min_lon, max_lon = min(lons) - pad_lon, max(lons) + pad_lon
    min_lat, max_lat = min(lats) - pad_lat, max(lats) + pad_lat

    longest_mi = max(line.length_m for line in lines) / M_PER_MILE
    area = longest_mi * 2 * radius_mi * 1.4
    spacing = max(4.0, math.sqrt(area / max_points))

    for _ in range(25):
        dlat = spacing / 69.0
        dlon = spacing / (69.0 * max(math.cos(math.radians(mid_lat)), 0.2))
        # Align the grid to multiples of the step so nearby requests reuse cached forecasts.
        lat0 = math.floor(min_lat / dlat) * dlat
        lon0 = math.floor(min_lon / dlon) * dlon
        points: list[LonLat] = []
        lat = lat0
        while lat <= max_lat:
            lon = lon0
            while lon <= max_lon:
                p = (round(lon, 4), round(lat, 4))
                if index.near(p):
                    points.append(p)
                lon += dlon
            lat += dlat
        if len(points) <= max_points:
            return points, round(spacing, 2)
        spacing *= 1.12
    return points[:max_points], round(spacing, 2)

"""Small geometry helpers. Coordinates are (lon, lat) tuples, like GeoJSON."""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field

EARTH_RADIUS_M = 6_371_008.8
M_PER_MILE = 1609.344

LonLat = tuple[float, float]


def haversine_m(a: LonLat, b: LonLat) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(a: LonLat, b: LonLat) -> float:
    lon1, lat1 = map(math.radians, a)
    lon2, lat2 = map(math.radians, b)
    y = math.sin(lon2 - lon1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lon2 - lon1)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def destination_point(origin: LonLat, bearing: float, distance_m: float) -> LonLat:
    lon1, lat1 = map(math.radians, origin)
    brg = math.radians(bearing)
    d = distance_m / EARTH_RADIUS_M
    lat2 = math.asin(math.sin(lat1) * math.cos(d) + math.cos(lat1) * math.sin(d) * math.cos(brg))
    lon2 = lon1 + math.atan2(
        math.sin(brg) * math.sin(d) * math.cos(lat1),
        math.cos(d) - math.sin(lat1) * math.sin(lat2),
    )
    return (((math.degrees(lon2) + 540) % 360) - 180, math.degrees(lat2))


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


@dataclass
class TimedPolyline:
    """A route geometry with cumulative distance (m) and driving time (s) per vertex."""

    coords: list[LonLat]
    cum_dist: list[float] = field(default_factory=list)
    cum_time: list[float] = field(default_factory=list)

    @classmethod
    def build(cls, coords: list[LonLat], seg_durations: list[float] | None, max_speed_mps: float):
        """Build from coordinates and (optional) per-segment durations.

        Segment distances are always recomputed from the geometry so that they are
        consistent with the coordinates. Each segment's speed is capped at
        ``max_speed_mps`` (trucks are slower than the car profile of public routers).
        """
        if len(coords) < 2:
            raise ValueError("Route geometry needs at least two points")
        seg_d = [haversine_m(coords[i], coords[i + 1]) for i in range(len(coords) - 1)]
        if seg_durations is None or len(seg_durations) != len(seg_d):
            seg_t = [d / max_speed_mps for d in seg_d]
        else:
            seg_t = []
            for d, t in zip(seg_d, seg_durations):
                min_t = d / max_speed_mps
                seg_t.append(max(t, min_t))
        cum_d, cum_t = [0.0], [0.0]
        for d, t in zip(seg_d, seg_t):
            cum_d.append(cum_d[-1] + d)
            cum_t.append(cum_t[-1] + t)
        return cls(coords=list(coords), cum_dist=cum_d, cum_time=cum_t)

    @property
    def length_m(self) -> float:
        return self.cum_dist[-1]

    @property
    def driving_s(self) -> float:
        return self.cum_time[-1]

    def at_distance(self, dist_m: float) -> tuple[LonLat, float]:
        """Point and cumulative driving time at a distance along the line."""
        dist_m = min(max(dist_m, 0.0), self.length_m)
        i = bisect.bisect_right(self.cum_dist, dist_m) - 1
        i = min(max(i, 0), len(self.coords) - 2)
        span = self.cum_dist[i + 1] - self.cum_dist[i]
        t = 0.0 if span <= 0 else (dist_m - self.cum_dist[i]) / span
        a, b = self.coords[i], self.coords[i + 1]
        point = (_lerp(a[0], b[0], t), _lerp(a[1], b[1], t))
        return point, _lerp(self.cum_time[i], self.cum_time[i + 1], t)

    def at_time(self, drive_s: float) -> tuple[LonLat, float]:
        """Point and cumulative distance after ``drive_s`` seconds of driving."""
        drive_s = min(max(drive_s, 0.0), self.driving_s)
        i = bisect.bisect_right(self.cum_time, drive_s) - 1
        i = min(max(i, 0), len(self.coords) - 2)
        span = self.cum_time[i + 1] - self.cum_time[i]
        t = 0.0 if span <= 0 else (drive_s - self.cum_time[i]) / span
        a, b = self.coords[i], self.coords[i + 1]
        point = (_lerp(a[0], b[0], t), _lerp(a[1], b[1], t))
        return point, _lerp(self.cum_dist[i], self.cum_dist[i + 1], t)

    def resample(self, step_m: float) -> list[LonLat]:
        n = max(1, int(self.length_m // step_m))
        pts = [self.at_distance(i * step_m)[0] for i in range(n + 1)]
        if self.length_m - n * step_m > 1:
            pts.append(self.coords[-1])
        return pts


class PointIndex:
    """Grid hash for 'is this point within R metres of any indexed point' queries."""

    def __init__(self, points: list[LonLat], radius_m: float):
        self.radius_m = radius_m
        self.cell = max(radius_m / 111_000.0, 1e-4)  # cell size in degrees of latitude
        self.buckets: dict[tuple[int, int], list[LonLat]] = {}
        for p in points:
            self.buckets.setdefault(self._key(p), []).append(p)

    def _key(self, p: LonLat) -> tuple[int, int]:
        # Longitude cells are scaled by latitude so a cell is roughly square on the ground.
        lat_scale = max(math.cos(math.radians(p[1])), 0.2)
        return (int(math.floor(p[0] * lat_scale / self.cell)), int(math.floor(p[1] / self.cell)))

    def near(self, p: LonLat) -> bool:
        kx, ky = self._key(p)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for q in self.buckets.get((kx + dx, ky + dy), ()):
                    if haversine_m(p, q) <= self.radius_m:
                        return True
        return False


def simplify(coords: list[LonLat], tolerance_deg: float = 0.0003) -> list[LonLat]:
    """Ramer–Douglas–Peucker simplification (iterative), used only for map output."""
    if len(coords) < 3:
        return list(coords)
    keep = [False] * len(coords)
    keep[0] = keep[-1] = True
    stack = [(0, len(coords) - 1)]
    tol2 = tolerance_deg * tolerance_deg
    while stack:
        start, end = stack.pop()
        ax, ay = coords[start]
        bx, by = coords[end]
        dx, dy = bx - ax, by - ay
        seg2 = dx * dx + dy * dy
        best_i, best_d = -1, -1.0
        for i in range(start + 1, end):
            px, py = coords[i]
            if seg2 == 0:
                d2 = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
                d2 = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d2 > best_d:
                best_i, best_d = i, d2
        if best_d > tol2:
            keep[best_i] = True
            stack.append((start, best_i))
            stack.append((best_i, end))
    return [c for c, k in zip(coords, keep) if k]

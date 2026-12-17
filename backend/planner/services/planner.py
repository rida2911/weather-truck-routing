"""Trip planning: routes -> checkpoints -> weather at ETA -> risk -> recommendation."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from django.conf import settings

from . import geocoding, hos, mock, routing, weather
from .corridor import corridor_grid
from .geo import M_PER_MILE, LonLat, TimedPolyline
from .http import UpstreamError
from .risk import LEVEL_NAMES, NO_TRAVEL, assess

log = logging.getLogger(__name__)
ROUTE_IDS = "ABC"
MAX_HEATMAP_POINTS = 400
HEATMAP_HOURS = 48


def _providers():
    if settings.PROVIDERS == "mock":
        return mock.route_options, mock.forecasts, mock.geocode
    return routing.route_options, weather.forecasts, geocoding.search


def search_places(q: str) -> list[dict]:
    return _providers()[2](q)


# ---------------------------------------------------------------- checkpoints

@dataclass
class Checkpoint:
    mile: float
    point: LonLat
    drive_s: float
    elapsed_s: float
    covers_mi: float = 0.0


def make_checkpoints(line: TimedPolyline, interval_mi: float, hos_enabled: bool) -> list[Checkpoint]:
    """Checkpoints every ``interval_mi`` miles, plus the destination.

    Each checkpoint 'covers' the stretch of road closer to it than to its neighbours
    (half the gap on each side), so risk miles add up exactly to the route length.
    """
    total_mi = line.length_m / M_PER_MILE
    miles = [i * interval_mi for i in range(int(total_mi // interval_mi) + 1)]
    if total_mi - miles[-1] > 0.05:
        miles.append(total_mi)
    cps = []
    for m in miles:
        point, drive_s = line.at_distance(m * M_PER_MILE)
        cps.append(Checkpoint(m, point, drive_s, hos.elapsed_seconds(drive_s, hos_enabled)))
    for i, cp in enumerate(cps):
        left = (cp.mile - cps[i - 1].mile) / 2 if i > 0 else 0.0
        right = (cps[i + 1].mile - cp.mile) / 2 if i < len(cps) - 1 else 0.0
        cp.covers_mi = left + right
    return cps


# ---------------------------------------------------------------- scoring

def summarize(cp_rows: list[dict], total_mi: float) -> dict:
    risk_miles = {name: 0.0 for name in LEVEL_NAMES}
    weighted = 0.0
    max_level = 0
    for row in cp_rows:
        risk_miles[LEVEL_NAMES[row["level"]]] += row["covers_mi"]
        weighted += row["level"] * row["covers_mi"]
        max_level = max(max_level, row["level"])
    return {
        "risk_miles": {k: round(v, 1) for k, v in risk_miles.items()},
        "avg_risk": round(weighted / total_mi, 3) if total_mi else 0.0,
        "max_level": max_level,
        "max_level_name": LEVEL_NAMES[max_level],
    }


AVG_RISK_STEP = 0.1  # average-risk differences smaller than a tenth of a level are a tie


def ranking_key(route: dict) -> tuple:
    """Lower is better. Order follows the brief; No Travel miles come first because
    they are worse than Severe (the brief's list starts at Severe).

    Average risk is compared in steps of 0.1 of a level. Without this, a near-zero
    difference (0.02 vs 0.04, i.e. one Moderate checkpoint) would pick a route that is
    many hours longer, which is not "balancing weather risk and travel time".
    Severe/High miles are compared exactly: those are real hazards.
    """
    rm = route["risk_miles"]
    return (
        round(rm["No Travel"], 1),
        round(rm["Severe"], 1),
        round(rm["High"], 1),
        round(route["avg_risk"] / AVG_RISK_STEP),
        route["elapsed_s"],
    )


CRITERIA = [
    ("No Travel miles", lambda r: r["risk_miles"]["No Travel"], "mi"),
    ("Severe miles", lambda r: r["risk_miles"]["Severe"], "mi"),
    ("High miles", lambda r: r["risk_miles"]["High"], "mi"),
    ("average risk", lambda r: r["avg_risk"], ""),
    ("travel time", lambda r: r["elapsed_s"] / 3600, "h"),
]


def explain(best: dict, others: list[dict]) -> str:
    """One sentence on why ``best`` won, using the first criterion that separated it."""
    if not others:
        return f"Route {best['id']} is the only route available."
    runner = min(others, key=ranking_key)
    bk, rk = ranking_key(best), ranking_key(runner)
    for (label, get, unit), b, r in zip(CRITERIA, bk, rk):
        if b != r:
            bv, rv = get(best), get(runner)
            fmt = (lambda v: f"{v:.1f} {unit}".strip()) if unit else (lambda v: f"{v:.2f}")
            if label == "travel time":
                return (f"Route {best['id']} has the same weather exposure as Route {runner['id']} "
                        f"and is faster ({fmt(bv)} vs {fmt(rv)}).")
            return (f"Route {best['id']} has the fewest {label} "
                    f"({fmt(bv)} vs {fmt(rv)} on Route {runner['id']}).")
    return f"Route {best['id']} and Route {runner['id']} are tied; Route {best['id']} listed first."


# ---------------------------------------------------------------- main entry
#
# Planning runs in two steps so the forecast can be fetched either by the server or by
# the browser (WEATHER_SOURCE=client). Free weather APIs rate-limit per IP, and the
# outbound IPs of shared hosts such as Render are used by many apps at once.
#   1. prepare(): routes, checkpoints and ETAs, plus the list of forecast points needed
#   2. score():   weather at each ETA -> risk -> ranking -> response


@dataclass
class Prepared:
    options: list
    checkpoints: list[list[Checkpoint]]
    departure_ts: float
    load_lbs: float
    interval_mi: int
    hos_enabled: bool
    grid: list[LonLat]
    grid_spacing_mi: float

    @property
    def weather_points(self) -> list[tuple[float, float]]:
        keys = (weather.grid_key(*cp.point) for cps in self.checkpoints for cp in cps)
        return list(dict.fromkeys(keys))

    @property
    def last_eta(self) -> float:
        return self.departure_ts + max(cps[-1].elapsed_s for cps in self.checkpoints)


def prepare(origin: LonLat, destination: LonLat, departure_ts: float, load_lbs: float,
            interval_mi: int, hos_enabled: bool) -> Prepared:
    route_fn = _providers()[0]
    t0 = time.monotonic()
    options = route_fn(origin, destination, 3)
    log.info("routing: %d options in %.1fs", len(options), time.monotonic() - t0)
    checkpoints = [make_checkpoints(o.line, interval_mi, hos_enabled) for o in options]
    grid, spacing = corridor_grid([o.line for o in options])
    return Prepared(options, checkpoints, departure_ts, load_lbs, interval_mi, hos_enabled, grid, spacing)


def fetch_weather(prep: Prepared) -> dict:
    """Server-side forecast fetch for a prepared plan."""
    t1 = time.monotonic()
    series = _providers()[1](prep.weather_points, prep.departure_ts, prep.last_eta)
    log.info("weather: %d points in %.1fs", len(series), time.monotonic() - t1)
    return series


def plan_trip(origin: LonLat, destination: LonLat, departure_ts: float, load_lbs: float,
              interval_mi: int, hos_enabled: bool) -> dict:
    """One-shot planning with server-side weather (used by /api/plan and the tests)."""
    prep = prepare(origin, destination, departure_ts, load_lbs, interval_mi, hos_enabled)
    return score(prep, fetch_weather(prep))


def score(prep: Prepared, series_by_key: dict) -> dict:
    departure_ts, load_lbs, hos_enabled = prep.departure_ts, prep.load_lbs, prep.hos_enabled
    routes = []
    for rid, opt, cps in zip(ROUTE_IDS, prep.options, prep.checkpoints):
        line = opt.line
        total_mi = line.length_m / M_PER_MILE
        rows = []
        for cp in cps:
            eta = departure_ts + cp.elapsed_s
            series = series_by_key.get(weather.grid_key(*cp.point))
            wx = series.at(eta) if series else None
            if wx is None:
                raise UpstreamError("weather", "forecast missing for part of the route")
            a = assess(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_lbs)
            rows.append({
                "mile": round(cp.mile, 1),
                "lon": round(cp.point[0], 5), "lat": round(cp.point[1], 5),
                "eta": int(eta),
                "utc_offset_s": series.utc_offset_s, "tz": series.tz_abbr,
                "tz_name": getattr(series, "tz_name", ""),
                "wind_mph": round(wx["wind_mph"], 1), "gust_mph": round(wx["gust_mph"], 1),
                "rain_in_hr": round(wx["rain_in_hr"], 3), "snow_in_hr": round(wx["snow_in_hr"], 3),
                "temp_f": round(wx["temp_f"]),
                "level": a.level, "level_name": a.name, "index": a.index,
                "drivers": list(a.drivers),
                "covers_mi": round(cp.covers_mi, 2),
            })

        elapsed = hos.elapsed_seconds(line.driving_s, hos_enabled)
        stops = []
        for s in hos.stops_for_trip(line.driving_s, hos_enabled):
            pt, dist = line.at_time(s.drive_s)
            stops.append({"kind": s.kind, "start": int(departure_ts + s.start_s),
                          "duration_s": int(s.duration_s), "mile": round(dist / M_PER_MILE, 1),
                          "lon": round(pt[0], 5), "lat": round(pt[1], 5)})

        step = max(600.0, elapsed / 400)
        timeline, t = [], 0.0
        while True:
            pt, _ = line.at_time(hos.drive_at_elapsed(t, hos_enabled))
            timeline.append([int(t), round(pt[0], 5), round(pt[1], 5)])
            if t >= elapsed:
                break
            t = min(t + step, elapsed)

        route = {
            "id": rid,
            "summary": opt.summary,
            "source": opt.source,
            "distance_mi": round(total_mi, 1),
            "drive_s": int(line.driving_s),
            "elapsed_s": int(elapsed),
            "arrival": int(departure_ts + elapsed),
            "geometry": [[round(x, 5), round(y, 5)] for x, y in line.resample(max(300.0, line.length_m / 1500))],
            "checkpoints": rows,
            "stops": stops,
            "timeline": timeline,
        }
        route.update(summarize(rows, total_mi))
        routes.append(route)

    ordered = sorted(routes, key=ranking_key)
    for rank, r in enumerate(ordered, start=1):
        r["rank"] = rank
        r["recommended"] = rank == 1
    best = ordered[0]

    notes = []
    if len(routes) < 3:
        notes.append(f"Only {len(routes)} distinct route(s) exist between these places.")
    if best["risk_miles"]["No Travel"] > 0:
        notes.append("Every route crosses No Travel conditions at the planned time. "
                     "Consider a later departure or a lighter load.")
    return {
        "routes": routes,
        "recommended_id": best["id"],
        "recommendation": explain(best, [r for r in routes if r is not best]),
        "heatmap_grid": {"points": [list(p) for p in prep.grid], "spacing_mi": prep.grid_spacing_mi},
        "notes": notes,
        "meta": {
            "departure": int(departure_ts), "load_lbs": load_lbs, "interval_mi": prep.interval_mi,
            "hos": hos_enabled, "mock": settings.PROVIDERS == "mock",
            "level_names": LEVEL_NAMES, "no_travel_level": NO_TRAVEL,
        },
    }


def heatmap_hours(departure_ts: float) -> list[int]:
    base = int(departure_ts // 3600 * 3600)
    return [base + h * 3600 for h in range(HEATMAP_HOURS + 1)]


def heatmap(points: list[LonLat], departure_ts: float, load_lbs: float, series_by_key: dict | None = None) -> dict:
    """Risk and raw weather at each grid point for every hour 0..48 after departure.

    ``series_by_key`` holds forecasts the browser fetched; when absent the server fetches them.
    """
    hours = heatmap_hours(departure_ts)
    if series_by_key is None:
        series_by_key = _providers()[1](points, hours[0], hours[-1])
    risk, wind, rain, snow = [], [], [], []
    for ts in hours:
        r_row, w_row, p_row, s_row = [], [], [], []
        for p in points:
            s = series_by_key.get(weather.grid_key(*p))
            wx = s.at(ts) if s else None
            if wx is None:
                r_row.append(None); w_row.append(None); p_row.append(None); s_row.append(None)
                continue
            a = assess(wx["wind_mph"], wx["rain_in_hr"], wx["snow_in_hr"], load_lbs)
            r_row.append(round(a.index, 2))
            w_row.append(round(wx["wind_mph"], 1))
            p_row.append(round(wx["rain_in_hr"], 3))
            s_row.append(round(wx["snow_in_hr"], 3))
        risk.append(r_row); wind.append(w_row); rain.append(p_row); snow.append(s_row)
    return {"hours": hours, "points": [list(p) for p in points],
            "risk": risk, "wind": wind, "rain": rain, "snow": snow}

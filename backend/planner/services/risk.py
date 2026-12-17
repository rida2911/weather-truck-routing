"""Weather risk rules from the assessment brief.

Levels are integers so they can be compared and averaged:
    0 Low · 1 Moderate · 2 High · 3 Severe · 4 No Travel

Band edges: each band includes its lower bound (e.g. 25 mph is Moderate, 0.25 in/hr
of rain is High). The brief writes the top bands for rain/snow as ">1.00" / ">3.0",
so exactly 1.00 in/hr rain and 3.0 in/hr snow stay Severe.
"""
from __future__ import annotations

from dataclasses import dataclass

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = range(5)
LEVEL_NAMES = ["Low", "Moderate", "High", "Severe", "No Travel"]

# Upper edges (exclusive unless noted) of Low, Moderate, High, Severe.
WIND_EDGES_MPH = (25.0, 35.0, 45.0, 55.0)          # >= 55 -> No Travel
RAIN_EDGES_IN_HR = (0.10, 0.25, 0.50, 1.00)        # > 1.00 -> No Travel
SNOW_EDGES_IN_HR = (0.5, 1.0, 2.0, 3.0)            # > 3.0 -> No Travel

LOAD_NO_TRAVEL_LBS = 30_000   # 45–54 mph with load above this -> No Travel
LOAD_SEVERE_LBS = 40_000      # 35–44 mph with load above this -> Severe


def _band(value: float, edges: tuple[float, float, float, float], top_inclusive: bool) -> int:
    """Return 0..4 for a value. The last edge is inclusive for rain/snow ('>' in brief)."""
    for level, edge in enumerate(edges[:3]):
        if value < edge:
            return level
    last = edges[3]
    if value < last or (top_inclusive and value == last):
        return SEVERE
    return NO_TRAVEL


def wind_level(mph: float) -> int:
    return _band(mph, WIND_EDGES_MPH, top_inclusive=False)


def rain_level(in_hr: float) -> int:
    return _band(in_hr, RAIN_EDGES_IN_HR, top_inclusive=True)


def snow_level(in_hr: float) -> int:
    return _band(in_hr, SNOW_EDGES_IN_HR, top_inclusive=True)


def wind_level_with_load(mph: float, load_lbs: float) -> tuple[int, str | None]:
    """Apply the load rules on top of the wind band. Returns (level, rule note)."""
    base = wind_level(mph)
    if base == NO_TRAVEL:
        return NO_TRAVEL, None
    if base == SEVERE and load_lbs > LOAD_NO_TRAVEL_LBS:
        return NO_TRAVEL, f"45–54 mph wind with load over {LOAD_NO_TRAVEL_LBS:,} lb"
    if base == HIGH and load_lbs > LOAD_SEVERE_LBS:
        return SEVERE, f"35–44 mph wind with load over {LOAD_SEVERE_LBS:,} lb"
    return base, None


def _index(value: float, edges: tuple[float, float, float, float]) -> float:
    """Continuous 0..4 index whose integer part matches the band (for heatmap shading)."""
    lo = 0.0
    for level, edge in enumerate(edges):
        if value < edge:
            return level + (value - lo) / (edge - lo) * 0.999
        lo = edge
    return 4.0


@dataclass(frozen=True)
class Assessment:
    level: int
    index: float           # continuous 0..4, floor(index) == level
    wind_level: int
    rain_level: int
    snow_level: int
    drivers: tuple[str, ...]  # human readable reasons for the final level

    @property
    def name(self) -> str:
        return LEVEL_NAMES[self.level]


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lbs: float) -> Assessment:
    w_level, load_note = wind_level_with_load(wind_mph, load_lbs)
    r_level = rain_level(rain_in_hr)
    s_level = snow_level(snow_in_hr)
    level = max(w_level, r_level, s_level)

    index = max(
        _index(wind_mph, WIND_EDGES_MPH),
        _index(rain_in_hr, RAIN_EDGES_IN_HR),
        _index(snow_in_hr, SNOW_EDGES_IN_HR),
    )
    # Exact top edges for rain/snow are still Severe; keep floor(index) == level.
    index = min(max(index, float(level)), level + 0.999 if level < NO_TRAVEL else 4.0)

    drivers: list[str] = []
    if level > LOW:
        if w_level == level:
            drivers.append(load_note or f"Wind {wind_mph:.0f} mph")
        if r_level == level:
            drivers.append(f"Rain {rain_in_hr:.2f} in/hr")
        if s_level == level:
            drivers.append(f"Snow {snow_in_hr:.2f} in/hr")
    return Assessment(level, round(index, 3), w_level, r_level, s_level, tuple(drivers))

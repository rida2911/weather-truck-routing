"""Simplified FMCSA hours-of-service model for property-carrying drivers.

- 30-minute break after 8 hours of driving
- 10-hour off-duty rest after 11 hours of driving

With these two rules a driving day is: drive 8h, break 0.5h, drive 3h, rest 10h.
(The 14-hour window is never the binding limit in this cycle: 8 + 0.5 + 3 = 11.5h.)

The model converts "driving seconds since departure" into "clock seconds since
departure", so weather is sampled at the time the truck really reaches each
checkpoint on long trips.
"""
from __future__ import annotations

from dataclasses import dataclass

HOUR = 3600.0
DRIVE_BEFORE_BREAK = 8 * HOUR
BREAK = 0.5 * HOUR
DRIVE_PER_DAY = 11 * HOUR
REST = 10 * HOUR
CYCLE_ELAPSED = DRIVE_PER_DAY + BREAK + REST  # 21.5h per full driving day


@dataclass(frozen=True)
class Stop:
    kind: str            # "break" | "rest"
    drive_s: float       # driving time completed when the stop starts
    start_s: float       # clock offset from departure when the stop starts
    duration_s: float


def elapsed_seconds(drive_s: float, enabled: bool = True) -> float:
    """Clock time needed to complete ``drive_s`` seconds of driving.

    A stop is only added if there is still driving left after it, so arriving
    exactly at the 11-hour mark does not add a rest.
    """
    if not enabled or drive_s <= 0:
        return max(drive_s, 0.0)
    full_days = int(drive_s // DRIVE_PER_DAY)
    rem = drive_s - full_days * DRIVE_PER_DAY
    if rem == 0 and full_days > 0:
        # Arrived exactly at the end of a driving day: no rest after the last one.
        full_days -= 1
        rem = DRIVE_PER_DAY
    elapsed = full_days * CYCLE_ELAPSED
    if rem > DRIVE_BEFORE_BREAK:
        elapsed += rem + BREAK
    else:
        elapsed += rem
    return elapsed


def drive_at_elapsed(elapsed_s: float, enabled: bool = True) -> float:
    """Inverse of :func:`elapsed_seconds`: driving completed after ``elapsed_s`` on the clock."""
    if not enabled or elapsed_s <= 0:
        return max(elapsed_s, 0.0)
    cycles = int(elapsed_s // CYCLE_ELAPSED)
    r = elapsed_s - cycles * CYCLE_ELAPSED
    drive = cycles * DRIVE_PER_DAY
    if r <= DRIVE_BEFORE_BREAK:
        return drive + r
    if r <= DRIVE_BEFORE_BREAK + BREAK:
        return drive + DRIVE_BEFORE_BREAK
    if r <= DRIVE_PER_DAY + BREAK:
        return drive + r - BREAK
    return drive + DRIVE_PER_DAY


def stops_for_trip(total_drive_s: float, enabled: bool = True) -> list[Stop]:
    """All mandatory stops strictly before arrival."""
    if not enabled:
        return []
    stops: list[Stop] = []
    day = 0
    while True:
        day_start_drive = day * DRIVE_PER_DAY
        break_drive = day_start_drive + DRIVE_BEFORE_BREAK
        if break_drive >= total_drive_s:
            break
        stops.append(Stop("break", break_drive, elapsed_seconds(break_drive), BREAK))
        rest_drive = day_start_drive + DRIVE_PER_DAY
        if rest_drive >= total_drive_s:
            break
        stops.append(Stop("rest", rest_drive, elapsed_seconds(rest_drive), REST))
        day += 1
    return stops

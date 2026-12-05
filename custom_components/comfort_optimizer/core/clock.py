"""Shared wall-clock and UTC helpers for the core modules.

`last_wall_exit` finds the real instant a local wall-clock time was last
reached, correct across DST transitions (skipped and repeated hours).
`parse_utc` reads a stored ISO 8601 time back as UTC. Both are used by the
modules that persist state or check daily wall-clock times (occupancy,
windows).

Standard library only.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import Any

from .validation import _US, is_aware

__all__ = ["last_wall_exit", "parse_utc"]


def last_wall_exit(now_local: datetime, end: time, now: datetime) -> datetime | None:
    """The latest instant at or before `now` (UTC) when the window was left.

    That is when the wall clock in `now_local`'s time zone reached `end`
    from below, on today's or yesterday's date (see `_exits`): on a DST
    spring-forward day an `end` inside the skipped hour is reached at the
    transition itself, and on a fall-back day an `end` inside the repeated
    hour is reached twice, of which the later one not after `now` counts.
    An `end` equal to the first wall time of the repeated hour (01:00 in New
    York) is reached only once: the second time, the clock jumps back to it
    from above. Never later than the real exit, so a stale end cannot
    re-occupy a zone that has already gone unoccupied. None if there is no
    such instant.
    """
    zone = now_local.tzinfo
    exits: list[datetime] = []
    for days_back in (0, 1):
        try:
            day = now_local.date() - timedelta(days=days_back)
            exits.extend(_exits(datetime.combine(day, end), zone))
        except OverflowError:
            continue
    return max((t for t in exits if t <= now), default=None)


def _exits(wall: datetime, zone: tzinfo | None) -> list[datetime]:
    """The UTC instants at which the wall clock in `zone` reaches naive `wall`
    from below (the moment before reads earlier than `wall`).

    One for an ordinary time and two for a time inside a repeated
    (fall-back) hour. The first wall time of the repeated hour gives only its
    first occurrence: the second is where the clock jumps back from later
    readings, not a crossing from below. A skipped (spring-forward) time gives
    the transition instant that skips it.
    """
    found: list[datetime] = []
    for fold in (0, 1):
        instant = wall.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if (
            _wall(instant, zone) == wall
            and _wall(instant - _US, zone) < wall
            and instant not in found
        ):
            found.append(instant)
    if found:
        return found
    # Skipped: find the first instant whose wall clock is at or past `wall`.
    # The two folds read `wall` with the offsets before and after the gap,
    # which bracket the transition.
    low, high = sorted(
        wall.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1)
    )
    if not _wall(low, zone) < wall <= _wall(high, zone):
        return []
    while high - low > _US:
        mid = low + (high - low) // 2
        if _wall(mid, zone) >= wall:
            high = mid
        else:
            low = mid
    return [high]


def _wall(instant: datetime, zone: tzinfo | None) -> datetime:
    """The naive wall-clock reading of `instant` in `zone`."""
    return instant.astimezone(zone).replace(tzinfo=None)


def parse_utc(value: Any) -> datetime | None:
    """A UTC datetime from an aware ISO 8601 string, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if not is_aware(parsed):
            return None
        # Raises OverflowError when UTC cannot express it, e.g.
        # "0001-01-01T00:00:00+14:00".
        return parsed.astimezone(UTC)
    except (ValueError, OverflowError):
        return None

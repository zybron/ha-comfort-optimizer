"""Zone occupancy and the setback limits allowed while a zone is unoccupied.

`OccupancyTracker` turns the zone's occupancy sensors into one occupied flag:
occupied as soon as any sensor is on, unoccupied only after all of them have
been off for the delay (30 minutes by default). A bedroom zone is held
occupied through the sleep window, because motion sensors miss people who
are asleep, and the delay then runs from the end of the window. A zone
without sensors is always occupied.

`setback_limits` widens a zone's normal limits toward its unoccupied limits,
but only as far as the thermal model says the zone can be brought back to
the normal limits within the recovery time, so walking into an unoccupied
room never means a long wait. A missing or low-confidence model gets a
shallow setback of 2 degrees F (converted to the home's unit) instead.

Standard library only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from .clock import last_wall_exit, parse_utc
from .comfort import in_window, temp_delta
from .model import STEP
from .types import ComfortLimits, ComfortSettings, ThermalParams
from .validation import (
    check_aware,
    check_bool,
    check_finite,
    check_positive_timedelta,
    check_unit,
    finite_float,
)

DEFAULT_DELAY = timedelta(minutes=30)
# Setback beyond the normal limits without a trusted model (degrees F).
LOW_CONFIDENCE_SETBACK_F = 2.0

# The ThermalParams fields the recovery drift uses.
_DRIFT_FIELDS = ("a", "g", "c_cool", "c_heat", "max_cool_kwh", "max_heat_kwh")


class OccupancyTracker:
    """Whether one zone is occupied, from its sensors and the sleep window.

    `delay` is how long every sensor must be off before the zone counts as
    unoccupied. `bedroom` holds the zone occupied during the sleep window.
    `has_sensors` False means the zone has no occupancy sensors and is always
    occupied.

    `last_on` is the last moment the zone was known to be occupied (see
    `update`), as a UTC datetime, and `occupied` is the result of the last
    `update`. Both survive a restart through `to_dict` and `from_dict`. A
    fresh tracker has `last_on` None and `occupied` True.

    Raises ValueError unless `delay` is a positive timedelta and `bedroom`
    and `has_sensors` are bools.
    """

    def __init__(
        self,
        delay: timedelta = DEFAULT_DELAY,
        bedroom: bool = False,
        has_sensors: bool = False,
    ) -> None:
        self.delay = check_positive_timedelta(delay, "delay")
        self.bedroom = check_bool(bedroom, "bedroom")
        self.has_sensors = check_bool(has_sensors, "has_sensors")
        self.last_on: datetime | None = None
        self.occupied = True

    def update(
        self, now_local: datetime, any_on: bool, s: ComfortSettings
    ) -> bool:
        """Record the sensors' state at `now_local`; return whether occupied.

        `any_on` is True if any of the zone's sensors is on now. `now_local`
        must be time-zone aware and in the home's local time zone: the sleep
        window (`s.sleep_start` to `s.sleep_end`, which may cross midnight)
        is compared against its wall-clock reading as given. Elapsed time is
        always measured in UTC, so DST transitions neither shorten nor
        stretch the delay.

        Without sensors the zone is always occupied. Otherwise any sensor on
        sets `last_on` to now and makes the zone occupied at once; with all
        sensors off it stays occupied while less than `delay` has passed
        since `last_on`. The first update with sensors (no `last_on` yet)
        counts as an "on", so a restart without restored state starts
        occupied, which is the comfort-safe choice. A `last_on` later than
        now (the clock moved backwards) is moved back to now.

        A bedroom zone counts as on throughout the sleep window: inside it,
        `last_on` is set to now; after it, `last_on` is moved up to the real
        instant the window was last left, if that is earlier (on DST days
        that is the transition when `sleep_end` is skipped, or the latest
        past occurrence when it is repeated). So the zone stays occupied
        until the window's end + `delay`, however long ago the last update
        inside the window was.

        Raises ValueError if `now_local` is not an aware datetime (or cannot
        be expressed in UTC) or `any_on` is not a bool.
        """
        check_aware(now_local, "now_local")
        check_bool(any_on, "any_on")
        if not self.has_sensors:
            self.occupied = True
            return True
        try:
            now = now_local.astimezone(UTC)
        except OverflowError:
            raise ValueError("now_local is out of range for UTC") from None
        if any_on or self.last_on is None or self.last_on > now:
            self.last_on = now
        if self.bedroom:
            if in_window(now_local, s.sleep_start, s.sleep_end):
                self.last_on = now
            elif s.sleep_start != s.sleep_end:
                ended = last_wall_exit(now_local, s.sleep_end, now)
                if ended is not None and self.last_on < ended <= now:
                    self.last_on = ended
        occupied = now - self.last_on < self.delay
        self.occupied = occupied
        return occupied

    def to_dict(self) -> dict[str, Any]:
        """The state to restore with `from_dict`, JSON-safe.

        `last_on` is an ISO 8601 string in UTC (or None). The configuration
        (`delay`, `bedroom`, `has_sensors`) is not included.
        """
        last_on = None if self.last_on is None else self.last_on.isoformat()
        return {"last_on": last_on, "occupied": self.occupied}

    @classmethod
    def from_dict(
        cls,
        data: Any,
        *,
        delay: timedelta = DEFAULT_DELAY,
        bedroom: bool = False,
        has_sensors: bool = False,
    ) -> OccupancyTracker:
        """A tracker with this configuration and the state saved by `to_dict`.

        State that is missing or malformed (not a mapping, `last_on` not an
        ISO 8601 string with a time zone that UTC can express, `occupied` not
        a bool, or no `last_on` at all) gives the fresh state instead; `data`
        never makes this raise. `last_on` is converted to UTC. The
        configuration is checked as in the constructor.
        """
        tracker = cls(delay=delay, bedroom=bedroom, has_sensors=has_sensors)
        if not isinstance(data, Mapping):
            return tracker
        last_on = parse_utc(data.get("last_on"))
        occupied = data.get("occupied")
        if last_on is None or not isinstance(occupied, bool):
            return tracker
        tracker.last_on = last_on
        tracker.occupied = occupied
        return tracker


def setback_limits(
    normal: ComfortLimits,
    unocc: ComfortLimits,
    p: ThermalParams | None,
    t_out: float,
    recovery: timedelta,
    unit: str,
    mass: float | None = None,
) -> ComfortLimits:
    """The comfort limits for an unoccupied zone right now.

    `normal` are the limits that would apply if the zone were occupied and
    `unocc` the unoccupied limits, both in `unit`; `t_out` is the current
    outdoor temperature in `unit`.

    The max may rise above `normal.max_temp` by the cooling drift: how far
    the zone can be pulled back down within `recovery` at full cooling,
    against the outdoor and steady gains at `normal.max_temp`:

        steps * (|c_cool|*max_cool_kwh - max(0, a*(t_out - max) + g))

    where `steps` is `recovery` in 15-minute model steps (fractional; 20
    minutes is 4/3). The min may fall below `normal.min_temp` by the heating
    drift, which mirrors it:

        steps * (c_heat*max_heat_kwh - max(0, a*(min - t_out) - g))

    With `mass` (the stored heat) and a model that uses it, the gains at each
    limit also include `b * (mass - limit)`.

    Each drift is floored at 0. When there is no model (`p` None), it is
    low-confidence, or any of its `a`, `g`, `c_cool`, `c_heat`,
    `max_cool_kwh`, `max_heat_kwh` or the drifts are not finite, both drifts
    are 2 degrees F (converted to `unit`) instead.

    The widened limits never pass the unoccupied limits, and never fall
    inside the normal ones even if `unocc` is narrower than `normal`. The
    humidity goal is `unocc.humidity_goal`.

    Raises ValueError for an unsupported `unit`, a `recovery` that is not a
    positive timedelta, or a non-finite `t_out` or limit.
    """
    check_unit(unit)
    outdoor = check_finite(t_out, "t_out")
    check_positive_timedelta(recovery, "recovery")
    normal_min = check_finite(normal.min_temp, "normal.min_temp")
    normal_max = check_finite(normal.max_temp, "normal.max_temp")
    unocc_min = check_finite(unocc.min_temp, "unocc.min_temp")
    unocc_max = check_finite(unocc.max_temp, "unocc.max_temp")
    humidity_goal = check_finite(unocc.humidity_goal, "unocc.humidity_goal")

    drifts = None
    if p is not None and not p.low_confidence:
        steps = recovery / STEP
        drifts = _recovery_drifts(p, outdoor, normal_min, normal_max, steps, mass)
    if drifts is None:
        shallow = temp_delta(unit, LOW_CONFIDENCE_SETBACK_F)
        drifts = (shallow, shallow)
    cool_drift, heat_drift = drifts

    max_temp = max(normal_max, min(unocc_max, normal_max + cool_drift))
    min_temp = min(normal_min, max(unocc_min, normal_min - heat_drift))
    return ComfortLimits(min_temp, max_temp, humidity_goal)


def _recovery_drifts(
    p: ThermalParams,
    t_out: float,
    normal_min: float,
    normal_max: float,
    steps: float,
    mass: float | None,
) -> tuple[float, float] | None:
    """(cooling, heating) drift, each floored at 0; None if not finite."""
    values = [finite_float(getattr(p, name)) for name in _DRIFT_FIELDS]
    if None in values:
        return None
    a, g, c_cool, c_heat, max_cool, max_heat = values
    # What pushes the zone up at its max, and down at its min, per step.
    b, stored = finite_float(p.b), finite_float(mass)
    if b is None or b <= 0 or stored is None:
        b, stored = 0.0, 0.0
    push_up = max(0.0, a * (t_out - normal_max) + g + b * (stored - normal_max))
    push_down = max(0.0, a * (normal_min - t_out) - g + b * (normal_min - stored))
    cool = steps * (abs(c_cool) * max_cool - push_up)
    heat = steps * (c_heat * max_heat - push_down)
    if not (math.isfinite(cool) and math.isfinite(heat)):
        return None
    return max(0.0, cool), max(0.0, heat)

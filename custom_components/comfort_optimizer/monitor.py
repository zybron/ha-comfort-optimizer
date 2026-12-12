"""Comfort monitoring: minutes outside the comfort limits, the comfort alert, cost today.

`ComfortMonitor` is the one source of these counters. The coordinator calls
`update` for every zone once per cycle and on every change of a zone's
temperature or humidity entity (`reading_entities`), and `add_cost` for
every sampled step. The monitor is saved with the home state (`to_dict`,
`from_dict`).

Counting. Each update adds the time since that zone's previous update,
at most 15 minutes, while the previous reading was outside the limits
(temperature outside them, or humidity above the goal + 5). The first
update, and the first after one that was not counting, adds nothing.
An update that is not counting (`zone_counting`) also ends the incident.

Alert. An incident starts with a reading outside the limits and ends only
after 10 continuous minutes back inside them (shorter dips, such as sensor
noise at a limit, neither end it nor start a new one). Its clock advances
with the same capped elapsed time, dips included. Once it reaches 30
minutes, `update` returns True on an outside reading, once per incident;
`async_send_alert` delivers it.

Rollover is by the local date: today's minutes and the cost reset at the
date change, the month's minutes at the month change. It is checked on
every call. Time counted by an update after midnight (or after a month
change) goes to the new day (or month), including the part of its interval
before the change.

Per-zone minutes are whole minutes (floored); the total is the sum of the
per-zone values.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_CLIMATE, CONF_HUMIDITY_SENSORS, CONF_TEMP_SENSORS
from .core.clock import parse_utc
from .core.types import ComfortLimits
from .core.validation import UNIT_C, finite_float, fmt_value
from .notices import async_notify
from .textutil import ascii_text
from .zone import ZoneStatus

if TYPE_CHECKING:
    from .zone import ZoneRuntime

_LOGGER = logging.getLogger(__name__)

# The most time one update adds.
MAX_STEP = timedelta(minutes=15)
# Minutes of one incident that make the alert.
ALERT_AFTER_MIN = 30.0
# Continuous time back inside the limits that ends an incident.
END_AFTER = timedelta(minutes=10)
# Floating-point slack when flooring minutes.
_EPS = 1e-9
# Humidity above the goal by more than this is outside.
RH_MARGIN = 5.0
ALERT_TITLE = "Comfort alert"
# Statuses in which a zone is not counted (besides shadow, open windows,
# a manual pause and no reading).
_NOT_COUNTED = (
    ZoneStatus.HANDS_OFF,
    ZoneStatus.STALE_DATA,
    ZoneStatus.WINDOWS_OPEN,
    ZoneStatus.PAUSED_MANUAL,
)

type Period = Literal["today", "month"]


def is_outside(t_in: float, rh_in: float | None, limits: ComfortLimits) -> bool:
    """True when `t_in` is outside the limits, or a known `rh_in` is above goal + 5."""
    if t_in < limits.min_temp or t_in > limits.max_temp:
        return True
    return rh_in is not None and rh_in > limits.humidity_goal + RH_MARGIN


def alert_message(zone_name: str, t_in: float, unit: str) -> str:
    """The comfort alert's message (plain ASCII); `unit` is the home unit."""
    letter = "C" if unit == UNIT_C else "F"
    return ascii_text(
        f"{zone_name} has been outside its comfort range for 30 minutes "
        f"(now {fmt_value(round(t_in, 1))}{letter}). Comfort Optimizer could not keep "
        "it in range; check the HVAC."
    )


async def async_send_alert(
    hass: HomeAssistant, home_cfg: Mapping[str, Any], zone_name: str, t_in: float, unit: str
) -> None:
    """Send the comfort alert (no buttons). Never raises."""
    try:
        await async_notify(hass, home_cfg, ALERT_TITLE, alert_message(zone_name, t_in, unit), None)
    except Exception:  # noqa: BLE001 - a failed alert never breaks control
        _LOGGER.exception("Could not send the comfort alert for %s", zone_name)


def reading_entities(zone_cfg: Mapping[str, Any]) -> set[str]:
    """The entities a zone's temperature and humidity are read from."""
    return {
        zone_cfg[CONF_CLIMATE],
        *(zone_cfg.get(CONF_TEMP_SENSORS) or []),
        *(zone_cfg.get(CONF_HUMIDITY_SENSORS) or []),
    }


def zone_counting(zone: ZoneRuntime, control: bool, home_open: bool) -> bool:
    """True when the zone's minutes outside count.

    Not while disabled or hands-off (`control` False), in shadow, before its
    first cycle or reading, stale, paused for a manual change (the person's
    own setting is in force, not ours), or while the house (`home_open`) or
    the zone's own windows are open.
    """
    return (
        control
        and not zone.shadow
        and zone.has_cycled
        and zone.t_in is not None
        and zone.status not in _NOT_COUNTED
        and not zone.is_paused(dt_util.utcnow())
        and not home_open
        and not zone.own_windows_open()
    )


@dataclass(slots=True)
class _ZoneCount:
    """One zone's counters and its incident."""

    today: float = 0.0
    month: float = 0.0
    # The previous counting update (UTC), and whether it was outside.
    last: datetime | None = None
    outside: bool = False
    # Minutes of the current incident (None: no incident).
    incident: float | None = None
    alerted: bool = False
    # When the readings came back inside during the incident (UTC).
    inside_since: datetime | None = None

    def stop(self) -> None:
        """Not counting: the next update adds nothing; the incident ends."""
        self.last, self.outside = None, False
        self.end_incident()

    def end_incident(self) -> None:
        self.incident, self.alerted, self.inside_since = None, False, None

    def to_dict(self) -> dict[str, Any]:
        return {
            "today": self.today,
            "month": self.month,
            "last": None if self.last is None else self.last.isoformat(),
            "outside": self.outside,
            "incident": self.incident,
            "alerted": self.alerted,
            "inside_since": None if self.inside_since is None else self.inside_since.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Any) -> _ZoneCount | None:
        """None if `data` is malformed."""
        if not isinstance(data, dict):
            return None
        today, month = _minutes(data.get("today")), _minutes(data.get("month"))
        raw_last, raw_incident = data.get("last"), data.get("incident")
        raw_inside = data.get("inside_since")
        last, inside_since = parse_utc(raw_last), parse_utc(raw_inside)
        incident = None if raw_incident is None else _minutes(raw_incident)
        outside, alerted = data.get("outside"), data.get("alerted")
        if (
            today is None
            or month is None
            or (raw_last is not None and last is None)
            or (raw_incident is not None and incident is None)
            or (raw_inside is not None and inside_since is None)
            or not isinstance(outside, bool)
            or not isinstance(alerted, bool)
        ):
            return None
        return cls(today, month, last, outside, incident, alerted, inside_since)


def _minutes(value: Any) -> float | None:
    """A finite, non-negative number of minutes, else None."""
    number = finite_float(value)
    return number if number is not None and number >= 0 else None


def _load_costs(raw: Any) -> dict[str, float]:
    """The per-zone costs saved by `to_dict`; none (an older store) or bad entries: zeros."""
    if not isinstance(raw, dict):
        return {}
    costs = {zone_id: finite_float(value) for zone_id, value in raw.items()}
    return {z: c for z, c in costs.items() if isinstance(z, str) and c is not None}


class ComfortMonitor:
    """Minutes outside the comfort limits per zone and in total, the alert, cost today."""

    def __init__(self, day: date | None = None) -> None:
        self._day = dt_util.now().date() if day is None else day
        self._zones: dict[str, _ZoneCount] = {}
        self._cost = 0.0
        # Today's cost per zone, the HVAC and the dehumidifier apart.
        self._zone_hvac_cost: dict[str, float] = {}
        self._zone_dehum_cost: dict[str, float] = {}
        # What the zone's baseline (its plain thermostat and dehumidifier)
        # would have cost today, and what the zone actually cost in the same
        # steps (the steps the baseline ran, with the dehumidifier only where
        # the baseline simulated it).
        self._zone_baseline_cost: dict[str, float] = {}
        self._zone_matched_cost: dict[str, float] = {}

    def _roll(self, now: datetime) -> None:
        """Reset today's counters at the local date change, the month's at the month change."""
        today = dt_util.as_local(now).date()
        if today == self._day:
            return
        new_month = (today.year, today.month) != (self._day.year, self._day.month)
        self._day = today
        self._cost = 0.0
        self._zone_hvac_cost.clear()
        self._zone_dehum_cost.clear()
        self._zone_baseline_cost.clear()
        self._zone_matched_cost.clear()
        for count in self._zones.values():
            count.today = 0.0
            if new_month:
                count.month = 0.0

    def update(
        self,
        now: datetime,
        zone_id: str,
        t_in: float | None,
        rh_in: float | None,
        limits: ComfortLimits,
        counting: bool,
    ) -> bool:
        """Count the zone's time outside since its last update; True: send the alert."""
        self._roll(now)
        count = self._zones.setdefault(zone_id, _ZoneCount())
        if not counting or t_in is None:
            count.stop()
            return False
        if count.last is not None:
            elapsed = min(max(now - count.last, timedelta(0)), MAX_STEP)
            minutes = elapsed / timedelta(minutes=1)
            if count.outside:
                count.today += minutes
                count.month += minutes
            if count.incident is not None:
                count.incident += minutes
        count.last = now
        count.outside = is_outside(t_in, rh_in, limits)
        if count.incident is not None and count.inside_since is not None:
            if now - count.inside_since >= END_AFTER:
                count.end_incident()  # back inside long enough, before this reading
        if count.outside:
            count.inside_since = None
            if count.incident is None:
                count.incident = 0.0
            if count.incident >= ALERT_AFTER_MIN - _EPS and not count.alerted:
                count.alerted = True
                return True
        elif count.incident is not None and count.inside_since is None:
            count.inside_since = now
        return False

    def minutes(self, zone_id: str | None, period: Period) -> int:
        """Whole minutes outside, today or this month; `zone_id` None: all zones.

        Each zone's minutes are floored; the total is the sum of those.
        """
        self._roll(dt_util.utcnow())
        counts = self._zones.values() if zone_id is None else [self._zones.get(zone_id)]
        return sum(
            math.floor((c.today if period == "today" else c.month) + _EPS)
            for c in counts
            if c is not None
        )

    def add_cost(
        self, kwh: float, price: float, zone_id: str | None = None, dehum_kwh: float = 0.0
    ) -> None:
        """Add `kwh` (HVAC) and `dehum_kwh` at `price` to today's cost.

        A negative price is a credit. With a `zone_id` the two costs also go
        to that zone's own totals, apart. A non-finite cost is ignored.
        """
        self._roll(dt_util.utcnow())
        hvac, dehum = kwh * price, dehum_kwh * price
        cost = hvac + dehum
        if not math.isfinite(cost):
            return
        self._cost += cost
        if zone_id is not None:
            self._zone_hvac_cost[zone_id] = self._zone_hvac_cost.get(zone_id, 0.0) + hvac
            self._zone_dehum_cost[zone_id] = self._zone_dehum_cost.get(zone_id, 0.0) + dehum

    def zone_hvac_cost_today(self, zone_id: str) -> float:
        """The zone's HVAC cost so far today."""
        self._roll(dt_util.utcnow())
        return self._zone_hvac_cost.get(zone_id, 0.0)

    def zone_dehum_cost_today(self, zone_id: str) -> float:
        """The zone's dehumidifier cost so far today."""
        self._roll(dt_util.utcnow())
        return self._zone_dehum_cost.get(zone_id, 0.0)

    def zone_cost_today(self, zone_id: str) -> float:
        """The zone's HVAC and dehumidifier cost so far today."""
        self._roll(dt_util.utcnow())
        return self._zone_hvac_cost.get(zone_id, 0.0) + self._zone_dehum_cost.get(zone_id, 0.0)

    def add_baseline_cost(self, zone_id: str, cost: float, matched_actual: float) -> None:
        """Add one step's baseline cost and the zone's actual cost of the same step.

        Both are ignored if either is not finite.
        """
        self._roll(dt_util.utcnow())
        if math.isfinite(cost) and math.isfinite(matched_actual):
            self._zone_baseline_cost[zone_id] = self._zone_baseline_cost.get(zone_id, 0.0) + cost
            self._zone_matched_cost[zone_id] = (
                self._zone_matched_cost.get(zone_id, 0.0) + matched_actual
            )

    def zone_baseline_cost_today(self, zone_id: str) -> float:
        """The zone's baseline cost so far today."""
        self._roll(dt_util.utcnow())
        return self._zone_baseline_cost.get(zone_id, 0.0)

    def zone_saved_today(self, zone_id: str) -> float:
        """The baseline cost today minus the zone's actual cost of the same steps."""
        self._roll(dt_util.utcnow())
        return self._zone_baseline_cost.get(zone_id, 0.0) - self._zone_matched_cost.get(
            zone_id, 0.0
        )

    @property
    def cost_today(self) -> float:
        """The HVAC cost so far today."""
        self._roll(dt_util.utcnow())
        return self._cost

    def retain(self, zone_ids: set[str] | list[str]) -> None:
        """Forget the zones not in `zone_ids` (removed zones)."""
        for zone_id in set(self._zones) - set(zone_ids):
            del self._zones[zone_id]
        for costs in (
            self._zone_hvac_cost,
            self._zone_dehum_cost,
            self._zone_baseline_cost,
            self._zone_matched_cost,
        ):
            for zone_id in set(costs) - set(zone_ids):
                del costs[zone_id]

    # --- persistence ---

    def to_dict(self) -> dict[str, Any]:
        """The monitor's state (JSON-safe)."""
        return {
            "date": self._day.isoformat(),
            "cost_today": self._cost,
            "zone_hvac_cost": dict(self._zone_hvac_cost),
            "zone_dehum_cost": dict(self._zone_dehum_cost),
            "zone_baseline_cost": dict(self._zone_baseline_cost),
            "zone_matched_cost": dict(self._zone_matched_cost),
            "zones": {zone_id: c.to_dict() for zone_id, c in self._zones.items()},
        }

    @classmethod
    def from_dict(cls, data: Any) -> ComfortMonitor | None:
        """The monitor saved by `to_dict`; None if `data` is malformed.

        Counters of an earlier date are reset on the first call (rollover).
        """
        if not isinstance(data, dict):
            return None
        raw_day, zones = data.get("date"), data.get("zones")
        try:
            day = date.fromisoformat(raw_day) if isinstance(raw_day, str) else None
        except ValueError:
            day = None
        cost = finite_float(data.get("cost_today"))
        if day is None or cost is None or not isinstance(zones, dict):
            return None
        monitor = cls(day)
        monitor._cost = cost
        monitor._zone_hvac_cost = _load_costs(data.get("zone_hvac_cost"))
        monitor._zone_dehum_cost = _load_costs(data.get("zone_dehum_cost"))
        monitor._zone_baseline_cost = _load_costs(data.get("zone_baseline_cost"))
        monitor._zone_matched_cost = _load_costs(data.get("zone_matched_cost"))
        for zone_id, raw in zones.items():
            count = _ZoneCount.from_dict(raw)
            if not isinstance(zone_id, str) or count is None:
                return None
            monitor._zones[zone_id] = count
        return monitor

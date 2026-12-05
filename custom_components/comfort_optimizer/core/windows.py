"""Window advice: when to open the windows, when to close them, and the
notification state machine that drives the notices and the HVAC pause.

`open_favorable` decides, home-wide, whether outdoor air would help over the
next 2 hours of forecast. `close_reason` decides whether open windows should
be closed now. `WindowMachine` turns both into actions (notices, HVAC pause
and resume) and survives a restart through `to_dict` / `from_dict`.

The forecast window. Points are ordered by real time (UTC). The point
covering a moment is the latest point at or before it, provided it starts
no more than 90 minutes before the moment (`FORECAST_MAX_AGE`); an older
one is stale, as from a weather source that stopped updating, and then no
point covers the moment ("no forecast"). The look-ahead is
that covering point plus every point after the moment and before its end
(2 hours for opening; up to and including 30 minutes for the rain close).
Every point in it must pass every condition.

Temperature thresholds are 1 degree F converted to the home's unit with
`comfort.temp_delta` (0.6 in Celsius). Humidity thresholds are in %RH.

Standard library only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal

from . import psychro
from .clock import last_wall_exit, parse_utc
from .comfort import in_window, temp_delta
from .types import ComfortLimits, ComfortSettings, ForecastPoint, ZoneSnapshot
from .validation import (
    check_aware,
    check_bool,
    check_finite,
    check_unit,
    describe,
    finite_float,
)

# --- timings and thresholds ---------------------------------------------------

OPEN_LOOKAHEAD = timedelta(hours=2)
# The point covering now must start no earlier than this before now.
FORECAST_MAX_AGE = timedelta(minutes=90)
RAIN_CLOSE_LOOKAHEAD = timedelta(minutes=30)
# Rain: a chance of precipitation at or above this (%), or any amount above 0.
RAIN_PROBABILITY = 30.0
# Every temperature threshold, in degrees F (converted to the home's unit).
TEMP_THRESHOLD_F = 1.0
# Close when indoor RH is above the zone's goal by more than this (%RH).
INDOOR_RH_CLOSE_MARGIN = 5.0
SNOOZE = timedelta(hours=3)
CLOSE_REMINDER_SPACING = timedelta(minutes=30)
# Close notices n = 0, 1 and 2 (the first notice plus two reminders).
CLOSE_NOTICES = 3
FORGOTTEN_AT = time(23, 0)
AUTO_CLOSE_AT = time(23, 30)

# --- reasons (plain ASCII, shown to people) -------------------------------------

# open_favorable when not favorable, checked in this order.
REASON_QUIET = "quiet hours"
REASON_NOBODY_HOME = "nobody is home"
REASON_NO_FORECAST = "no forecast"
REASON_RAIN = "rain is forecast in the next 2 hours"
REASON_AQI_UNKNOWN = "air quality unknown"
REASON_AQI_POOR = "air quality is poor"
REASON_HUMIDITY_UNKNOWN = "outdoor humidity unknown"
REASON_TOO_HUMID = "outdoor air is too humid"
REASON_TOWARD_LIMIT = "outdoor air would push a zone toward a limit"
REASON_NO_HELP = "outdoor air would not help"
# open_favorable when favorable, by what outdoor air does for the zones now.
REASON_COOL = "outdoor air can cool the house"
REASON_WARM = "outdoor air can warm the house"
REASON_COOL_AND_WARM = "outdoor air can cool some zones and warm others"

# close_reason, checked in this order.
CLOSE_RAIN = "rain is forecast within 30 minutes"
CLOSE_NEAR_LIMIT = "a zone is near a comfort limit"
CLOSE_INDOOR_HUMID = "indoor humidity is too high"
CLOSE_NO_FORECAST = "no forecast"
CLOSE_NO_HELP = "outdoor air no longer helps"
CLOSE_HUMIDITY_UNKNOWN = "outdoor humidity unknown"
CLOSE_TOO_HUMID = "outdoor air is too humid"

# --- machine states and actions -------------------------------------------------

STATE_CLOSED = "closed"
STATE_OPEN = "open"

# An action is a tuple: its name, then its arguments.
Action = tuple[Any, ...]
NOTIFY_OPEN: Action = ("notify_open",)
NOTIFY_CLOSE_NAME = "notify_close"  # see notify_close(n)
NOTIFY_FORGOTTEN: Action = ("notify_forgotten",)
PAUSE_HVAC: Action = ("pause_hvac",)
RESUME_HVAC: Action = ("resume_hvac",)


def notify_close(n: int) -> Action:
    """The close notice action: ("notify_close", n), n = 0, 1 or 2."""
    return (NOTIFY_CLOSE_NAME, n)


USER_OPENED = "OPENED"
USER_CLOSED = "CLOSED"
USER_NOT_NOW = "NOT_NOW"
_USER_ACTIONS = (USER_OPENED, USER_CLOSED, USER_NOT_NOW)

_REGIMES = ("cool", "heat", "idle")
_FIELDS = (
    "state",
    "snooze_until",
    "notified_this_spell",
    "close_reminders_sent",
    "last_close_notice",
    "forgotten_reminded",
    "prev_modes",
    "opened_at",
)


# --- inputs -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Zone:
    """A validated ZoneSnapshot, numbers as floats."""

    t_in: float
    rh_in: float | None
    min_temp: float
    max_temp: float
    goal: float
    regime: str


def _to_utc(value: datetime, label: str) -> datetime:
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise ValueError(f"{label} is out of range for UTC") from None


def _later(now: datetime, span: timedelta) -> datetime:
    """`now + span` (UTC), capped at the latest datetime instead of overflowing."""
    try:
        return now + span
    except OverflowError:
        return datetime.max.replace(tzinfo=UTC)


def _earlier(now: datetime, span: timedelta) -> datetime:
    """`now - span` (UTC), capped at the earliest datetime instead of overflowing."""
    try:
        return now - span
    except OverflowError:
        return datetime.min.replace(tzinfo=UTC)


def _items(values: Any, label: str) -> list[Any]:
    if isinstance(values, (str, bytes, Mapping)) or not isinstance(values, Iterable):
        raise ValueError(f"{label} must be a sequence, got {describe(values)}")
    return list(values)


def _check_settings(s: Any) -> None:
    if not isinstance(s, ComfortSettings):
        raise ValueError(f"s must be ComfortSettings, got {describe(s)}")
    for name in ("quiet_start", "quiet_end"):
        value = getattr(s, name)
        if not isinstance(value, time):
            raise ValueError(f"s.{name} must be a time, got {describe(value)}")


def _points(forecast: Any) -> list[tuple[datetime, ForecastPoint]]:
    """(UTC start, point) pairs, ordered by real time."""
    points = []
    for point in _items(forecast, "forecast"):
        if not isinstance(point, ForecastPoint):
            raise ValueError(
                f"forecast must hold ForecastPoint items, got {describe(point)}"
            )
        check_aware(point.t, "forecast point time")
        points.append((_to_utc(point.t, "forecast point time"), point))
    points.sort(key=lambda pair: pair[0])
    return points


def _zones(zones: Any) -> list[_Zone]:
    checked = []
    for zone in _items(zones, "zones"):
        if not isinstance(zone, ZoneSnapshot):
            raise ValueError(f"zones must hold ZoneSnapshot items, got {describe(zone)}")
        if not isinstance(zone.zone_id, str):
            raise ValueError(f"zone_id must be a string, got {describe(zone.zone_id)}")
        name = f"zone {zone.zone_id}"
        if not isinstance(zone.limits, ComfortLimits):
            raise ValueError(
                f"{name} limits must be ComfortLimits, got {describe(zone.limits)}"
            )
        if not isinstance(zone.regime, str) or zone.regime not in _REGIMES:
            shown = zone.regime if isinstance(zone.regime, str) else describe(zone.regime)
            raise ValueError(f"{name} regime must be cool, heat or idle, got {shown}")
        rh_in = None
        if zone.rh_in is not None:
            rh_in = check_finite(zone.rh_in, f"{name} rh_in")
        checked.append(
            _Zone(
                t_in=check_finite(zone.t_in, f"{name} t_in"),
                rh_in=rh_in,
                min_temp=check_finite(zone.limits.min_temp, f"{name} limits.min_temp"),
                max_temp=check_finite(zone.limits.max_temp, f"{name} limits.max_temp"),
                goal=check_finite(
                    zone.limits.humidity_goal, f"{name} limits.humidity_goal"
                ),
                regime=zone.regime,
            )
        )
    return checked


def _split(
    points: list[tuple[datetime, ForecastPoint]],
    now: datetime,
    span: timedelta,
    *,
    include_end: bool,
) -> tuple[list[ForecastPoint], list[ForecastPoint]]:
    """(points covering `now`, points after `now` within `span`).

    The covering points are every point at the latest start at or before
    `now` (usually one), or none when that start is more than
    `FORECAST_MAX_AGE` before `now`. `include_end` keeps a point starting
    exactly at `now + span`.
    """
    end = _later(now, span)
    starts = [t for t, _ in points if t <= now]
    cover_t = max(starts) if starts else None
    if cover_t is not None and cover_t < _earlier(now, FORECAST_MAX_AGE):
        cover_t = None
    covering = [p for t, p in points if t == cover_t]
    ahead = [
        p for t, p in points if now < t and (t <= end if include_end else t < end)
    ]
    return covering, ahead


# --- conditions -------------------------------------------------------------------


def _rains(point: ForecastPoint) -> bool:
    """Rain is forecast at this point. A missing (or non-numeric) field gives
    no evidence of rain."""
    chance = finite_float(point.precip_probability)
    amount = finite_float(point.precipitation)
    return (chance is not None and chance >= RAIN_PROBABILITY) or (
        amount is not None and amount > 0
    )


def _dew(point: ForecastPoint, temp: float, unit: str) -> float | None:
    """The point's dew point, else derived from its humidity, else None."""
    dew = finite_float(point.dew_point)
    if dew is not None:
        return dew
    humidity = finite_float(point.humidity)
    if humidity is None:
        return None
    try:
        return psychro.dew_point(temp, humidity, unit)
    except ValueError:
        return None


def _outdoor_rh(zone: _Zone, dew: float | None, unit: str) -> float | None:
    """The RH (%) outdoor air at `dew` would have at the zone's temperature,
    or None when `dew` is unknown or outside the formula's range."""
    if dew is None:
        return None
    try:
        return psychro.rh_at(zone.t_in, dew, unit)
    except ValueError:
        return None


def _in_band(zone: _Zone, temp: float, one: float) -> bool:
    """Outdoor `temp` is within [min + 1, max - 1] of the zone."""
    return zone.min_temp + one <= temp <= zone.max_temp - one


def _helps(zone: _Zone, temp: float, one: float) -> bool:
    """Outdoor `temp` moves the zone the way its plan is moving it."""
    if zone.regime == "cool":
        return temp <= zone.t_in - one
    if zone.regime == "heat":
        return temp >= zone.t_in + one
    return False


def _humidity_reason(
    points: list[ForecastPoint],
    zones: list[_Zone],
    unit: str,
    unknown: str,
    humid: str,
) -> str | None:
    """`unknown` if, at any point, outdoor RH at some zone's temperature
    cannot be worked out (no dew point and no usable humidity, or a dew point
    outside the formula's range); else `humid` if it is above some zone's
    humidity goal at any point; else None. None without zones."""
    dews = [_dew(p, float(p.temp), unit) for p in points]
    rhs = [(zone, _outdoor_rh(zone, dew, unit)) for dew in dews for zone in zones]
    if any(rh is None for _, rh in rhs):
        return unknown
    if any(rh > zone.goal for zone, rh in rhs):
        return humid
    return None


def open_favorable(
    now: datetime,
    forecast: Iterable[ForecastPoint],
    zones: Iterable[ZoneSnapshot],
    s: ComfortSettings,
    unit: str,
    aqi_good: bool | None,
    anyone_home: bool,
) -> tuple[bool, str]:
    """Whether now is a good time to open the windows: (favorable, reason).

    `now` must be time-zone aware and in the home's local time zone (quiet
    hours are compared against its wall-clock reading). Temperatures are in
    `unit`. `aqi_good` is None when an AQI source is configured but its
    value is unknown; the caller passes True when none is configured.

    Not favorable, with the reason of the first condition that fails, in
    this order:

    1. `REASON_QUIET`: now is in quiet hours (`s.quiet_start` to
       `s.quiet_end`).
    2. `REASON_NOBODY_HOME`: `anyone_home` is False.
    3. `REASON_NO_FORECAST`: no point covers now (none at or before it, or
       the latest one is more than 90 minutes old), or a point in the 2-hour
       window has a non-finite temperature.
    4. `REASON_RAIN`: a point in the window has a chance of precipitation of
       30 % or more, or more than 0 precipitation.
    5. `REASON_AQI_UNKNOWN` / `REASON_AQI_POOR`: `aqi_good` is None / False.
    6. `REASON_HUMIDITY_UNKNOWN`: at some point the outdoor RH at some
       zone's temperature cannot be worked out: no dew point and no usable
       humidity to derive it from, or a dew point outside the formula's
       range (`psychro.rh_at` raises). `REASON_TOO_HUMID`: at some point,
       some zone would see outdoor air above its humidity goal at its
       indoor temperature. Skipped without zones.
    7. `REASON_TOWARD_LIMIT`: at some point, the outdoor temperature is
       outside [min + 1, max - 1] of some zone's limits. `REASON_NO_HELP`:
       at some point, no zone is helped: a "cool" zone needs outdoor at or
       below t_in - 1, a "heat" zone at or above t_in + 1; "idle" zones are
       never helped (so no zones at all never helps).

    Favorable gives `REASON_COOL`, `REASON_WARM` or `REASON_COOL_AND_WARM`
    by which zones outdoor air helps at the point covering now.

    Raises ValueError for a naive `now`, an unsupported unit, an `s` that is
    not a ComfortSettings with datetime.time quiet hours, a non-bool
    `anyone_home` or `aqi_good` (None allowed), a forecast item that is not
    a ForecastPoint with an aware time, or a zone that is not a ZoneSnapshot
    with a string id, finite t_in and limits, a finite or None rh_in and a
    known regime. Missing or non-numeric optional forecast fields count as
    missing.
    """
    check_aware(now, "now")
    check_unit(unit)
    _check_settings(s)
    home = check_bool(anyone_home, "anyone_home")
    aqi = None if aqi_good is None else check_bool(aqi_good, "aqi_good")
    points = _points(forecast)
    checked = _zones(zones)
    now_utc = _to_utc(now, "now")

    if in_window(now, s.quiet_start, s.quiet_end):
        return False, REASON_QUIET
    if not home:
        return False, REASON_NOBODY_HOME
    covering, ahead = _split(points, now_utc, OPEN_LOOKAHEAD, include_end=False)
    window = covering + ahead
    if not covering or any(finite_float(p.temp) is None for p in window):
        return False, REASON_NO_FORECAST
    if any(_rains(p) for p in window):
        return False, REASON_RAIN
    if aqi is None:
        return False, REASON_AQI_UNKNOWN
    if not aqi:
        return False, REASON_AQI_POOR
    humidity = _humidity_reason(
        window, checked, unit, REASON_HUMIDITY_UNKNOWN, REASON_TOO_HUMID
    )
    if humidity is not None:
        return False, humidity
    one = temp_delta(unit, TEMP_THRESHOLD_F)
    temps = [float(p.temp) for p in window]
    if not all(_in_band(zone, t, one) for t in temps for zone in checked):
        return False, REASON_TOWARD_LIMIT
    if not all(any(_helps(zone, t, one) for zone in checked) for t in temps):
        return False, REASON_NO_HELP

    helped_now = {
        zone.regime
        for p in covering
        for zone in checked
        if _helps(zone, float(p.temp), one)
    }
    cools = "cool" in helped_now
    warms = "heat" in helped_now
    if cools and warms:
        return True, REASON_COOL_AND_WARM
    return True, REASON_COOL if cools else REASON_WARM


def close_reason(
    now: datetime,
    forecast: Iterable[ForecastPoint],
    zones: Iterable[ZoneSnapshot],
    s: ComfortSettings,
    unit: str,
) -> str | None:
    """Why open windows should be closed now, or None if they can stay open.

    Quiet hours, presence and air quality are not considered (`s` is taken
    for symmetry with `open_favorable` and not used), and neither is a
    zone's regime: zones run free while the windows are open. `now` must be
    time-zone aware.

    The first reason that applies, in this order:

    1. `CLOSE_RAIN`: rain (as in `open_favorable`) at the point covering now
       or at any point starting within the next 30 minutes (inclusive).
    2. `CLOSE_NEAR_LIMIT`: a zone's t_in is within 1 degree of (or past) its
       max while outdoor air is warmer than t_in, or of its min while
       outdoor air is cooler than t_in. Outdoor air at t_in exactly moves
       the zone neither way, so it does not close (that keeps close from
       contradicting `open_favorable`, whose band allows outdoor air at
       max - 1).
    3. `CLOSE_INDOOR_HUMID`: a zone's rh_in is above its goal + 5 %RH while
       outdoor air is not drier: its RH at the zone's t_in is at least
       rh_in (zones without rh_in are skipped).
    4. `CLOSE_NO_FORECAST`: no point covers now (none at or before it, or
       the latest one is more than 90 minutes old), or its temperature is
       not finite.
    5. `CLOSE_NO_HELP`: the outdoor temperature now is outside
       [min + 1, max - 1] of some zone.
    6. `CLOSE_HUMIDITY_UNKNOWN` / `CLOSE_TOO_HUMID`: outdoor humidity now is
       unknown, or outdoor air now is above some zone's humidity goal at
       its indoor temperature (as in `open_favorable`).

    In 2 and 3 the outdoor air is the point covering now; when it is
    missing or unusable (no covering point, a non-finite temperature, or
    unknown humidity), the zone closes on its own reading, as the safe side.

    Without zones there is nothing to protect: None.

    Whenever `open_favorable` is True, `close_reason` at the same moment
    with the same forecast and zones is None.

    Raises ValueError as `open_favorable` does for its shared arguments.
    """
    check_aware(now, "now")
    check_unit(unit)
    _check_settings(s)
    points = _points(forecast)
    checked = _zones(zones)
    now_utc = _to_utc(now, "now")
    one = temp_delta(unit, TEMP_THRESHOLD_F)
    if not checked:
        return None

    covering, soon = _split(points, now_utc, RAIN_CLOSE_LOOKAHEAD, include_end=True)
    if any(_rains(p) for p in covering + soon):
        return CLOSE_RAIN
    usable = bool(covering) and all(finite_float(p.temp) is not None for p in covering)
    outdoor = [float(p.temp) for p in covering] if usable else []
    dews = [_dew(p, float(p.temp), unit) for p in covering] if usable else []

    def warming(zone: _Zone) -> bool:
        return not usable or any(t > zone.t_in for t in outdoor)

    def cooling(zone: _Zone) -> bool:
        return not usable or any(t < zone.t_in for t in outdoor)

    def not_drier(zone: _Zone, rh_in: float) -> bool:
        rhs = [_outdoor_rh(zone, dew, unit) for dew in dews]
        return not rhs or any(rh is None or rh >= rh_in for rh in rhs)

    if any(
        (zone.t_in >= zone.max_temp - one and warming(zone))
        or (zone.t_in <= zone.min_temp + one and cooling(zone))
        for zone in checked
    ):
        return CLOSE_NEAR_LIMIT
    if any(
        zone.rh_in is not None
        and zone.rh_in > zone.goal + INDOOR_RH_CLOSE_MARGIN
        and not_drier(zone, zone.rh_in)
        for zone in checked
    ):
        return CLOSE_INDOOR_HUMID
    if not usable:
        return CLOSE_NO_FORECAST
    temps = [float(p.temp) for p in covering]
    if not all(_in_band(zone, t, one) for t in temps for zone in checked):
        return CLOSE_NO_HELP
    return _humidity_reason(
        covering, checked, unit, CLOSE_HUMIDITY_UNKNOWN, CLOSE_TOO_HUMID
    )


# --- the state machine ------------------------------------------------------------


class WindowMachine:
    """The windows' open/closed state, the notices and the HVAC pause.

    State (all restored by `to_dict` / `from_dict`):

    - `state`: "closed" or "open".
    - `snooze_until`: when a "Not now" snooze ends (UTC), or None.
    - `notified_this_spell`: an open notice went out in the current
      favorable spell, or the windows were open during it.
    - `close_reminders_sent`: close notices sent in this open spell (0-3).
    - `last_close_notice`: when the last close notice went out (UTC).
    - `forgotten_reminded`: the 23:00 reminder went out tonight (it is
      cleared outside 23:00-23:30, so it goes out at most once a night).
    - `prev_modes`: zone id -> HVAC mode before the pause. The HA layer
      fills it before acting on `PAUSE_HVAC` and reads it on
      `RESUME_HVAC`; the machine never changes it. Keys and values must be
      strings to survive `to_dict` / `from_dict`.
    - `opened_at`: when the current open spell began (UTC), or None.

    Elapsed times (snooze, reminder spacing, whether a spell began before
    23:00) are measured in UTC, so DST transitions never stretch or shorten
    them. The 23:00 and 23:30 instants are found from the local time given
    (`clock.last_wall_exit`, correct on DST days). A stored time later
    than now (the clock moved backwards) is moved back to now, and a snooze
    is never left longer than 3 hours.
    """

    def __init__(self) -> None:
        self.state: Literal["closed", "open"] = STATE_CLOSED
        self.snooze_until: datetime | None = None
        self.notified_this_spell = False
        self.close_reminders_sent = 0
        self.last_close_notice: datetime | None = None
        self.forgotten_reminded = False
        self.prev_modes: dict[str, str] = {}
        self.opened_at: datetime | None = None

    # -- events --

    def tick(
        self,
        now_local: datetime,
        favorable: bool,
        close_reason: str | None,
        sensors_mode: bool,
        sensors_open: bool | None,
    ) -> list[Action]:
        """Advance to `now_local`; return the actions to take, in order.

        `favorable` is `open_favorable`'s verdict and `close_reason` is
        `close_reason`'s result (None: no reason to close). `sensors_mode`
        is True when contact sensors decide the state; `sensors_open` is
        then whether any is open (None: unknown, no change).

        In this order:

        1. A tick that is not favorable ends the favorable spell
           (`notified_this_spell` False).
        2. Sensor mode with a known `sensors_open`: the state follows it,
           giving `PAUSE_HVAC` on a change to open and `RESUME_HVAC` on a
           change to closed. Otherwise (button mode, or sensor mode with the
           sensors unknown), while open, the forgotten tap:
           - auto-close (`RESUME_HVAC`) once a 23:30 local has passed since
             the spell began, provided the spell began before the 23:00
             that precedes that 23:30. This needs no tick inside any window:
             a first tick at 07:30 after an open at 22:00 still closes.
           - else `NOTIFY_FORGOTTEN` once a night, while the wall clock is in
             [23:00, 23:30) and the spell began before that 23:00.
        3. While open, a favorable tick marks the spell as notified, so
           closing during it sends no open notice.
        4. `NOTIFY_OPEN` when favorable, closed, not snoozed and not yet
           notified this spell.
        5. ("notify_close", n) while open with a close reason, for
           n = 0, 1, 2, at least 30 minutes apart; then nothing until the
           windows close. The count and spacing carry on if the reason
           clears and returns.

        Opening (by a tap or the sensors) starts a new open spell: close
        and forgotten counters reset, `opened_at` is now. Closing resets
        them too.

        Raises ValueError (changing nothing) for a naive `now_local`, a
        non-bool `favorable`, `sensors_mode` or `sensors_open` (None
        allowed), or a `close_reason` that is neither a string nor None.
        """
        check_aware(now_local, "now_local")
        fav = check_bool(favorable, "favorable")
        if close_reason is not None and not isinstance(close_reason, str):
            raise ValueError(
                f"close_reason must be a string or None, got {describe(close_reason)}"
            )
        sensors = check_bool(sensors_mode, "sensors_mode")
        is_open = None if sensors_open is None else check_bool(sensors_open, "sensors_open")
        now = _to_utc(now_local, "now_local")
        self._clamp(now)

        actions: list[Action] = []
        if not fav:
            self.notified_this_spell = False
        if sensors and is_open is not None:
            if is_open != (self.state == STATE_OPEN):
                actions.append(self._open(now) if is_open else self._close())
        elif self.state == STATE_OPEN:
            actions.extend(self._forgotten_tap(now_local, now))
        if fav and self.state == STATE_OPEN:
            self.notified_this_spell = True
        if (
            fav
            and self.state == STATE_CLOSED
            and self.snooze_until is None
            and not self.notified_this_spell
        ):
            self.notified_this_spell = True
            actions.append(NOTIFY_OPEN)
        if (
            self.state == STATE_OPEN
            and close_reason is not None
            and self.close_reminders_sent < CLOSE_NOTICES
            and (
                self.last_close_notice is None
                or now - self.last_close_notice >= CLOSE_REMINDER_SPACING
            )
        ):
            actions.append(notify_close(self.close_reminders_sent))
            self.close_reminders_sent += 1
            self.last_close_notice = now
        return actions

    def on_user(
        self,
        action: Literal["OPENED", "CLOSED", "NOT_NOW"],
        now_local: datetime,
        *,
        sensors_mode: bool = False,
    ) -> list[Action]:
        """Handle a notification button; return the actions to take.

        `OPENED` opens (`PAUSE_HVAC`), `CLOSED` closes (`RESUME_HVAC`);
        either is ignored when the state is already that, and in sensor mode
        (`sensors_mode` True), where the sensors decide. `NOT_NOW` snoozes
        open notices for 3 hours from now in either mode and returns no
        actions.

        Raises ValueError (changing nothing) for an unknown action, a naive
        `now_local` or a non-bool `sensors_mode`.
        """
        if not isinstance(action, str) or action not in _USER_ACTIONS:
            shown = action if isinstance(action, str) else describe(action)
            raise ValueError(f"action must be OPENED, CLOSED or NOT_NOW, got {shown}")
        check_aware(now_local, "now_local")
        sensors = check_bool(sensors_mode, "sensors_mode")
        now = _to_utc(now_local, "now_local")
        self._clamp(now)
        if action == USER_NOT_NOW:
            self.snooze_until = _later(now, SNOOZE)
            return []
        if sensors:
            return []
        if action == USER_OPENED:
            return [] if self.state == STATE_OPEN else [self._open(now)]
        return [] if self.state == STATE_CLOSED else [self._close()]

    # -- transitions --

    def _open(self, now: datetime) -> Action:
        self.state = STATE_OPEN
        self.opened_at = now
        self.notified_this_spell = True
        self._reset_spell()
        return PAUSE_HVAC

    def _close(self) -> Action:
        self.state = STATE_CLOSED
        self.opened_at = None
        self._reset_spell()
        return RESUME_HVAC

    def _reset_spell(self) -> None:
        self.close_reminders_sent = 0
        self.last_close_notice = None
        self.forgotten_reminded = False

    def _forgotten_tap(self, now_local: datetime, now: datetime) -> list[Action]:
        """While open without known sensors: 23:30 auto-close, 23:00 reminder."""
        opened = self.opened_at
        if opened is None:
            return []
        last_2330 = last_wall_exit(now_local, AUTO_CLOSE_AT, now)
        if last_2330 is not None and opened < last_2330:
            # The 23:00 of the same night: the latest 23:00 at or before it.
            night_2300 = last_wall_exit(
                last_2330.astimezone(now_local.tzinfo), FORGOTTEN_AT, last_2330
            )
            if night_2300 is not None and opened < night_2300:
                return [self._close()]
        if not in_window(now_local, FORGOTTEN_AT, AUTO_CLOSE_AT):
            self.forgotten_reminded = False
            return []
        last_2300 = last_wall_exit(now_local, FORGOTTEN_AT, now)
        if last_2300 is None or opened >= last_2300 or self.forgotten_reminded:
            return []
        self.forgotten_reminded = True
        return [NOTIFY_FORGOTTEN]

    def _clamp(self, now: datetime) -> None:
        """Move stored times later than `now` back to it; end a past snooze."""
        if self.last_close_notice is not None and self.last_close_notice > now:
            self.last_close_notice = now
        if self.opened_at is not None and self.opened_at > now:
            self.opened_at = now
        if self.snooze_until is not None:
            if self.snooze_until <= now:
                self.snooze_until = None
            elif self.snooze_until > _later(now, SNOOZE):
                self.snooze_until = _later(now, SNOOZE)

    # -- persistence --

    def to_dict(self) -> dict[str, Any]:
        """The state to restore with `from_dict`, JSON-safe.

        Times are ISO 8601 strings in UTC (or None); `prev_modes` is a copy.
        """

        def iso(value: datetime | None) -> str | None:
            return None if value is None else value.isoformat()

        return {
            "state": self.state,
            "snooze_until": iso(self.snooze_until),
            "notified_this_spell": self.notified_this_spell,
            "close_reminders_sent": self.close_reminders_sent,
            "last_close_notice": iso(self.last_close_notice),
            "forgotten_reminded": self.forgotten_reminded,
            "prev_modes": dict(self.prev_modes),
            "opened_at": iso(self.opened_at),
        }

    @classmethod
    def from_dict(cls, data: Any) -> WindowMachine:
        """A machine with the state saved by `to_dict`.

        Any missing or malformed field gives the fresh state (closed, empty
        `prev_modes`) instead; `data` never makes this raise. Malformed
        means: not a mapping; a missing key; `state` not "closed" or
        "open"; a time that is neither None nor an ISO 8601 string with a
        time zone that UTC can express; `notified_this_spell` or
        `forgotten_reminded` not a bool; `close_reminders_sent` not an int
        in 0-3; `prev_modes` not a mapping of strings to strings; or an
        open state without `opened_at`. Times are converted to UTC. Extra
        keys are ignored. A closed state drops `opened_at`.
        """
        fresh = cls()
        if not isinstance(data, Mapping) or any(key not in data for key in _FIELDS):
            return fresh
        state = data["state"]
        if not isinstance(state, str) or state not in (STATE_CLOSED, STATE_OPEN):
            return fresh
        times = {}
        for key in ("snooze_until", "last_close_notice", "opened_at"):
            value = data[key]
            parsed = None if value is None else parse_utc(value)
            if value is not None and parsed is None:
                return fresh
            times[key] = parsed
        notified = data["notified_this_spell"]
        reminded = data["forgotten_reminded"]
        if not isinstance(notified, bool) or not isinstance(reminded, bool):
            return fresh
        sent = data["close_reminders_sent"]
        if type(sent) is not int or not 0 <= sent <= CLOSE_NOTICES:
            return fresh
        modes = data["prev_modes"]
        if not isinstance(modes, Mapping) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in modes.items()
        ):
            return fresh
        if state == STATE_OPEN and times["opened_at"] is None:
            return fresh

        machine = cls()
        machine.state = state
        machine.snooze_until = times["snooze_until"]
        machine.notified_this_spell = notified
        machine.close_reminders_sent = sent
        machine.last_close_notice = times["last_close_notice"]
        machine.forgotten_reminded = reminded
        machine.prev_modes = dict(modes)
        machine.opened_at = times["opened_at"] if state == STATE_OPEN else None
        return machine

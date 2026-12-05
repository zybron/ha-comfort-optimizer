"""Resampling Home Assistant state history into fixed steps (15 minutes by default).

HA records a state only when it changes, so each raw series is a step
function: the value at time t is the latest state at or before t, and it stays
valid until the next state however long that is. The caller includes the
state in force at `start`, so a series may begin before the window.

Gaps: a non-numeric state ("unavailable", "unknown", "", "nan", or anything
that is not a numeric string or a finite real number) starts a gap. The last
numeric value is carried into the gap for at most 30 minutes (FILL_LIMIT);
after that the series has no value until its next numeric state. Consecutive
non-numeric states are one gap. A series has no value before its first numeric
state.

Time: `start` and `end` must be time-zone aware. All arithmetic is in UTC
(integer microseconds), so DST days get 23 or 25 hours of steps. Steps run
[start + i*step, start + (i+1)*step) for every step that fits entirely before
`end`. Raw timestamps must be aware; naive or malformed entries are skipped.
Raw series may be unsorted; they are sorted stably, so of two entries with the
same timestamp the later one in the input wins.

Each series is turned into sorted, non-overlapping segments (start, end,
value) once, then swept against the steps in one pass, so the cost is linear
in steps plus state changes.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from .psychro import dew_point
from .types import RawSeries, Sample
from .validation import (
    _US,
    check_aware,
    check_positive_timedelta,
    check_unit,
    describe,
    finite_float,
    is_aware,
    parse_finite_float,
)

DEFAULT_STEP = timedelta(minutes=15)
# How long the last numeric value is carried into a gap of non-numeric states.
FILL_LIMIT = timedelta(minutes=30)

POWER_KINDS = ("W", "kW", "Wh", "kWh")
COOLING_ACTIONS = frozenset({"cooling", "drying"})
HEATING_ACTIONS = frozenset({"heating"})
ON_STATE = "on"

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_US_PER_HOUR = 3_600_000_000
# Open end of a series' last segment: far beyond any real window.
_FOREVER = 2**62

# A segment of a series: [start_us, end_us) holding a value.
type _Segment = tuple[int, int, float]


@dataclass(frozen=True, slots=True, kw_only=True)
class ResampleRoles:
    """Which raw series plays which role. Every name is a key into `raw`.

    A key that is missing from `raw` counts as a series with no value at all.

    - `t_in`, `rh_in`: indoor temperature and humidity sensors, averaged.
      `t_in` needs at least one key; `rh_in` may be empty.
    - `t_out`: outdoor temperature. `dew_out`: outdoor dew point sensor. When
      `dew_out` is None, or has no value in a step, and `rh_out` is set, the
      dew point for that step is computed from `t_out` and `rh_out`.
    - `hvac_action`: the HVAC's action ("cooling", "drying", "heating", ...).
    - `power` and `power_kind`: HVAC power ("W", "kW") or a cumulative energy
      meter ("Wh", "kWh"). `rated_kw`: the HVAC's draw while running, used
      when there is no power reading.
    - `dehum_power` (W), or `dehum_state` ("on"/...) with `dehum_rated_w`:
      the dehumidifier's energy.
    - `occupancy`: binary sensors; the home is occupied if any is "on".
    - `unit`: the home's temperature unit, `validation.UNIT_F` or
      `validation.UNIT_C`.

    A key listed twice in `t_in`, `rh_in` or `occupancy` counts once.
    """

    t_in: list[str]
    rh_in: list[str] = field(default_factory=list)
    t_out: str
    dew_out: str | None = None
    rh_out: str | None = None
    hvac_action: str
    power: str | None = None
    power_kind: Literal["W", "kW", "Wh", "kWh"] | None = None
    rated_kw: float | None = None
    dehum_state: str | None = None
    dehum_power: str | None = None
    dehum_rated_w: float | None = None
    occupancy: list[str] = field(default_factory=list)
    unit: str


def resample(
    raw: Mapping[str, RawSeries],
    roles: ResampleRoles,
    start: datetime,
    end: datetime,
    step: timedelta = DEFAULT_STEP,
) -> list[Sample]:
    """Turn raw HA state history into one Sample per step in [start, end).

    Per step:
    - Temperatures and humidities are time-weighted averages over the part of
      the step that has a value. Several sensors in one role are averaged
      together, each weighted by the time it has a value, so a sensor that is
      unavailable (beyond the fill) is simply left out. A step where `t_in` or
      `t_out` has no value at all is dropped.
    - `dew_out`: the `dew_out` sensor's average if it has a value in the step;
      otherwise the dew point of the `t_out` and `rh_out` averages if `rh_out`
      is configured; otherwise None. Also None if `rh_out` has no value or the
      values are out of range for the dew point formula.
    - HVAC energy (kWh): a "W"/"kW" power is integrated over the covered part
      of the step; a "Wh"/"kWh" meter gives the value at the step end minus
      the value at the step start (a negative difference, a meter reset,
      gives 0). If the meter is missing at either boundary, or power covers
      less than half the step, or there is no power sensor, the estimate is
      `rated_kw` x the fraction of the step spent cooling/drying or heating;
      without `rated_kw` it is 0. The energy is split into `e_cool` and
      `e_heat` in proportion to the time spent cooling/drying and heating;
      if neither happened in the step, both are 0. In a step that is partly
      idle or fan-only, all of the measured energy (fan power included) is
      split between the active modes; it is dropped only when the whole step
      had no cooling, drying or heating.
    - `e_dehum` (kWh): `dehum_power` integrated as watts over the covered
      part of the step. If it covers less than half the step and
      `dehum_state` and `dehum_rated_w` are configured, or there is no
      `dehum_power`, the estimate is `dehum_rated_w` x the fraction of the
      step `dehum_state` was "on" (0 without both of those).
    - `occupied`: True if any occupancy sensor was "on" at any time in the
      step, False if none was, None if no occupancy sensor is configured.

    Raises ValueError for a naive `start` or `end`, an `end` before `start`,
    a non-positive `step`, or invalid `roles`. Bad data never raises.
    """
    check_aware(start, "start")
    check_aware(end, "end")
    check_positive_timedelta(step, "step")
    # Convert before comparing or subtracting: Python compares and subtracts
    # two datetimes that share a tzinfo by wall-clock time, which is wrong
    # across a DST transition.
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    if end_utc < start_utc:
        raise ValueError("end must not be before start")
    roles = _check_roles(roles)

    step_us = step // _US
    count = (end_utc - start_utc) // step
    if count == 0:
        return []
    origin = _to_us(start_utc)
    grid = _Grid(origin, step_us, count)

    def numeric(key: str | None) -> list[_Segment]:
        return _numeric_segments(_entries(raw, key))

    def averages(keys: Sequence[str]) -> list[float | None]:
        return grid.combined_average([numeric(key) for key in keys])

    t_in = averages(roles.t_in)
    t_out = grid.average(numeric(roles.t_out))
    rh_in = averages(roles.rh_in) if roles.rh_in else [None] * count

    dew_out: list[float | None] = [None] * count
    if roles.dew_out is not None:
        dew_out = grid.average(numeric(roles.dew_out))
    if roles.rh_out is not None and None in dew_out:
        computed = _dew_from_rh(t_out, grid.average(numeric(roles.rh_out)), roles.unit)
        dew_out = [d if d is not None else c for d, c in zip(dew_out, computed, strict=True)]

    hvac = _entries(raw, roles.hvac_action)
    cool_us = grid.covered(_state_segments(hvac, COOLING_ACTIONS))
    heat_us = grid.covered(_state_segments(hvac, HEATING_ACTIONS))
    energy = _hvac_energy(raw, roles, grid, cool_us, heat_us)
    e_dehum = _dehum_energy(raw, roles, grid)

    if roles.occupancy:
        on_us = [0] * count
        for key in roles.occupancy:
            for i, us in enumerate(grid.covered(_state_segments(_entries(raw, key), {ON_STATE}))):
                on_us[i] += us
        occupied: list[bool | None] = [us > 0 for us in on_us]
    else:
        occupied = [None] * count

    samples: list[Sample] = []
    for i in range(count):
        ti, to = t_in[i], t_out[i]
        if ti is None or to is None:
            continue
        cool, heat = cool_us[i], heat_us[i]
        active = cool + heat
        e = energy[i]
        e_cool = e * cool / active if active else 0.0
        e_heat = e * heat / active if active else 0.0
        samples.append(
            Sample(
                t=start_utc + i * step,
                t_in=ti,
                t_out=to,
                e_cool=e_cool,
                e_heat=e_heat,
                rh_in=rh_in[i],
                dew_out=dew_out[i],
                e_dehum=e_dehum[i],
                occupied=occupied[i],
            )
        )
    return samples


# --- Energy ---


def _hvac_energy(
    raw: Mapping[str, RawSeries],
    roles: ResampleRoles,
    grid: _Grid,
    cool_us: list[int],
    heat_us: list[int],
) -> list[float]:
    """HVAC energy per step in kWh, before the cooling/heating split."""
    step_h = grid.step_us / _US_PER_HOUR

    def rated(i: int) -> float:
        if roles.rated_kw is None:
            return 0.0
        return float(roles.rated_kw) * (cool_us[i] + heat_us[i]) / grid.step_us * step_h

    if roles.power is None:
        return [rated(i) for i in range(grid.count)]

    segments = _numeric_segments(_entries(raw, roles.power))
    kind = roles.power_kind
    to_kw = 1000.0 if kind in ("W", "Wh") else 1.0
    energy: list[float] = []
    if kind in ("W", "kW"):
        sums, covered = grid.integrate(segments)
        for i in range(grid.count):
            if 2 * covered[i] < grid.step_us:
                energy.append(rated(i))
            else:
                energy.append(sums[i] / to_kw / _US_PER_HOUR)
        return energy

    reading = grid.boundary_values(segments)
    for i in range(grid.count):
        before, after = reading[i], reading[i + 1]
        if before is None or after is None:
            energy.append(rated(i))
        else:
            energy.append(max(0.0, after - before) / to_kw)
    return energy


def _dehum_energy(raw: Mapping[str, RawSeries], roles: ResampleRoles, grid: _Grid) -> list[float]:
    """Dehumidifier energy per step in kWh (the same fallback rule as HVAC power)."""
    rated: list[float] | None = None
    if roles.dehum_state is not None and roles.dehum_rated_w is not None:
        on_us = grid.covered(_state_segments(_entries(raw, roles.dehum_state), {ON_STATE}))
        kw = float(roles.dehum_rated_w) / 1000.0
        rated = [kw * us / _US_PER_HOUR for us in on_us]
    if roles.dehum_power is None:
        return rated if rated is not None else [0.0] * grid.count
    sums, covered = grid.integrate(_numeric_segments(_entries(raw, roles.dehum_power)))
    energy: list[float] = []
    for i in range(grid.count):
        if rated is not None and 2 * covered[i] < grid.step_us:
            energy.append(rated[i])
        else:
            energy.append(sums[i] / 1000.0 / _US_PER_HOUR)
    return energy


def _dew_from_rh(
    t_out: list[float | None], rh_out: list[float | None], unit: str
) -> list[float | None]:
    result: list[float | None] = []
    for temp, rh in zip(t_out, rh_out, strict=True):
        if temp is None or rh is None:
            result.append(None)
            continue
        try:
            result.append(dew_point(temp, rh, unit))
        except ValueError:
            result.append(None)
    return result


# --- Series to segments ---


def _entries(raw: Mapping[str, RawSeries], key: str | None) -> list[tuple[int, Any]]:
    """The usable (time in UTC microseconds, state) entries of one series, sorted.

    A missing key, or a series that is not a list or tuple, gives no entries.
    Entries that are not a (datetime, state) pair, or whose datetime is naive,
    are skipped. The sort is stable, so entries with the same time keep their
    input order.
    """
    if key is None:
        return []
    series = raw.get(key)
    if not isinstance(series, (list, tuple)):
        return []
    entries: list[tuple[int, Any]] = []
    for item in series:
        try:
            when, state = item
        except (TypeError, ValueError):
            continue
        if isinstance(when, datetime) and is_aware(when):
            entries.append((_to_us(when), state))
    entries.sort(key=lambda entry: entry[0])
    return entries


def _numeric_segments(entries: list[tuple[int, Any]]) -> list[_Segment]:
    """Segments where a numeric series has a value, with the gap fill applied."""
    fill_us = FILL_LIMIT // _US
    segments: list[_Segment] = []
    last: float | None = None  # the last numeric value seen
    gap_start: int | None = None  # when the current run of non-numeric states began
    for index, (when, state) in enumerate(entries):
        following = entries[index + 1][0] if index + 1 < len(entries) else _FOREVER
        value = parse_finite_float(state)
        if value is not None:
            last, gap_start = value, None
            stop = following
        elif last is None:
            continue
        else:
            if gap_start is None:
                gap_start = when
            value = last
            stop = min(following, gap_start + fill_us)
        if when < stop:
            segments.append((when, stop, value))
    return segments


def _state_segments(entries: list[tuple[int, Any]], states: Collection[str]) -> list[_Segment]:
    """Segments where a series is in one of `states` (value 1.0). No gap fill."""
    segments: list[_Segment] = []
    for index, (when, state) in enumerate(entries):
        # The str check first: a non-string state may be unhashable.
        if not isinstance(state, str) or state not in states:
            continue
        following = entries[index + 1][0] if index + 1 < len(entries) else _FOREVER
        if when < following:
            segments.append((when, following, 1.0))
    return segments


# --- The step grid ---


class _Grid:
    """`count` steps of `step_us` microseconds from `origin` (UTC microseconds)."""

    __slots__ = ("count", "end", "origin", "step_us")

    def __init__(self, origin: int, step_us: int, count: int) -> None:
        self.origin = origin
        self.step_us = step_us
        self.count = count
        self.end = origin + step_us * count

    def integrate(self, segments: list[_Segment]) -> tuple[list[float], list[int]]:
        """Per step: the sum of value x overlap (microseconds) and the overlap.

        Each segment is split across the steps it overlaps, so the cost is
        linear in segments plus steps.
        """
        sums = [0.0] * self.count
        covered = [0] * self.count
        origin, step_us = self.origin, self.step_us
        for seg_start, seg_end, value in segments:
            lo = max(seg_start, origin)
            hi = min(seg_end, self.end)
            if lo >= hi:
                continue
            i = (lo - origin) // step_us
            while lo < hi:
                upto = min(hi, origin + (i + 1) * step_us)
                span = upto - lo
                sums[i] += value * span
                covered[i] += span
                lo = upto
                i += 1
        return sums, covered

    def covered(self, segments: list[_Segment]) -> list[int]:
        """Per step: the microseconds covered by `segments`."""
        return self.integrate(segments)[1]

    def average(self, segments: list[_Segment]) -> list[float | None]:
        """Per step: the time-weighted average over the covered part, or None."""
        return self.combined_average([segments])

    def combined_average(self, series: list[list[_Segment]]) -> list[float | None]:
        """Per step: the average of several series, each weighted by its coverage."""
        sums = [0.0] * self.count
        covered = [0] * self.count
        for segments in series:
            s, c = self.integrate(segments)
            for i in range(self.count):
                sums[i] += s[i]
                covered[i] += c[i]
        return [sums[i] / covered[i] if covered[i] else None for i in range(self.count)]

    def boundary_values(self, segments: list[_Segment]) -> list[float | None]:
        """The series' value at each of the count + 1 step boundaries, or None."""
        starts = [seg[0] for seg in segments]
        values: list[float | None] = []
        for i in range(self.count + 1):
            instant = self.origin + i * self.step_us
            index = bisect_right(starts, instant) - 1
            if index >= 0 and instant < segments[index][1]:
                values.append(segments[index][2])
            else:
                values.append(None)
        return values


# --- Validation ---


def _to_us(value: datetime) -> int:
    return (value - _EPOCH) // _US


def _check_roles(roles: ResampleRoles) -> ResampleRoles:
    """Validate `roles`; return a copy whose key lists have no duplicates."""
    check_unit(roles.unit)
    _check_keys(roles.t_in, "t_in")
    if not roles.t_in:
        raise ValueError("t_in needs at least one sensor key")
    _check_keys(roles.rh_in, "rh_in")
    _check_keys(roles.occupancy, "occupancy")
    for label in ("t_out", "hvac_action"):
        value = getattr(roles, label)
        if not isinstance(value, str):
            raise ValueError(f"{label} must be a sensor key, got {describe(value)}")
    for label in ("dew_out", "rh_out", "power", "dehum_state", "dehum_power"):
        value = getattr(roles, label)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label} must be a sensor key or None, got {describe(value)}")
    if roles.power is not None and roles.power_kind not in POWER_KINDS:
        kind = roles.power_kind
        shown = kind if isinstance(kind, str) else describe(kind)
        raise ValueError(
            f"power_kind must be one of {', '.join(POWER_KINDS)} when power is set, got {shown}"
        )
    for label in ("rated_kw", "dehum_rated_w"):
        value = getattr(roles, label)
        if value is None:
            continue
        number = finite_float(value)
        if number is None or number < 0:
            raise ValueError(
                f"{label} must be a finite number of at least 0 or None, got {describe(value)}"
            )
    return replace(
        roles,
        t_in=_unique(roles.t_in),
        rh_in=_unique(roles.rh_in),
        occupancy=_unique(roles.occupancy),
    )


def _check_keys(keys: Any, label: str) -> None:
    """Raise unless `keys` is a list or tuple of strings (a lone string is not)."""
    if not isinstance(keys, (list, tuple)) or not all(isinstance(k, str) for k in keys):
        raise ValueError(f"{label} must be a list of sensor keys, got {describe(keys)}")


def _unique(keys: Sequence[str]) -> list[str]:
    """`keys` without duplicates, in their first-seen order."""
    return list(dict.fromkeys(keys))

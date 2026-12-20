"""What a plain thermostat and a plain dehumidifier would have been doing.

The "Est. saved" feature compares the actual cost of a zone with the cost of
the baseline: what the zone's own thermostat (and dehumidifier) schedule did
before the optimizer took over. `derive_schedule` and `derive_dehum_schedule`
learn that schedule from the pre-optimizer history of the devices, per
(is_weekend, local hour) cell; `baseline_step` and `baseline_dehum_step`
simulate one step of it with the learned thermal and humidity models.

A history point holds its value from its time until the next point (or the
end of the window), clipped to [start, end]. Each such interval contributes
its duration to every (weekend, local hour) cell it overlaps, in proportion,
bucketed by the supplied `zone` (so it follows the local wall clock across
daylight saving changes). Weekend is Saturday and Sunday in `zone`. A cell's
value is the time-weighted median; when the weights split exactly in half the
lower of the two middle values wins. Points with a naive time are skipped and
points may come in any order.

Pure Python: standard library and the core types only.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

from .humidity import predict_rh
from .model import predict_step
from .types import ComfortSettings, HumidityParams, ThermalParams
from .validation import is_aware

Cell = tuple[bool, int]

_HOURS = 24
_ALL_CELLS: tuple[Cell, ...] = tuple((w, h) for w in (False, True) for h in range(_HOURS))
_COOL_MODES = frozenset({"cool", "heat_cool", "auto"})
_HEAT_MODES = frozenset({"heat", "heat_cool", "auto"})


@dataclass(frozen=True, slots=True)
class SetpointPoint:
    """The thermostat's state from time `t` on.

    `mode` is its hvac_mode; `low` / `high` are target_temp_low / _high (both
    the single temperature in single-setpoint modes).
    """

    t: datetime
    mode: str
    low: float | None
    high: float | None


@dataclass(frozen=True, slots=True)
class DehumPoint:
    """The dehumidifier's state from time `t` on (None: unknown)."""

    t: datetime
    on: bool | None
    target: float | None


# --- Weighted statistics over (weekend, hour) cells -------------------------


def _chunks(t0: datetime, t1: datetime, zone: tzinfo) -> Iterator[tuple[Cell, int]]:
    """Split [t0, t1) at local hour boundaries: (cell, microseconds) pieces.

    `t0` and `t1` must be in UTC, so that every sum and difference is elapsed
    time; `zone` is only used to name the cell of each piece.
    """
    cur = t0
    while cur < t1:
        local = cur.astimezone(zone)
        to_boundary = timedelta(
            minutes=60 - local.minute,
            seconds=-local.second,
            microseconds=-local.microsecond,
        )
        nxt = min(cur + to_boundary, t1)
        yield (local.weekday() >= 5, local.hour), (nxt - cur) // timedelta(microseconds=1)
        cur = nxt


def _intervals(
    points: Sequence[Any], start: datetime, end: datetime
) -> Iterator[tuple[Any, datetime, datetime]]:
    """Each usable point with the part of its hold inside [start, end), in UTC.

    Everything is converted to UTC first: datetimes sharing a ZoneInfo
    compare and subtract by wall clock, which is wrong across a DST change.
    """
    if not (is_aware(start) and is_aware(end)):
        return
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        return
    usable = sorted(
        (
            (p.t.astimezone(UTC), p)
            for p in points
            if isinstance(p.t, datetime) and is_aware(p.t)
        ),
        key=lambda pair: pair[0],
    )
    for i, (at, point) in enumerate(usable):
        held_until = usable[i + 1][0] if i + 1 < len(usable) else end
        t0, t1 = max(at, start), min(held_until, end)
        if t0 < t1:
            yield point, t0, t1


def _median(pairs: list[tuple[float, int]]) -> float | None:
    """Weighted median of (value, weight); the lower middle value on a tie."""
    total = sum(w for _, w in pairs)
    if total <= 0:
        return None
    seen = 0
    for value, weight in sorted(pairs):
        seen += weight
        if 2 * seen >= total:
            return value
    return None  # unreachable


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _cell_medians(samples: dict[Cell, list[tuple[float, int]]]) -> dict[Cell, float] | None:
    """A median for all 48 cells (empty ones take the overall median), or None."""
    everything = [pair for pairs in samples.values() for pair in pairs]
    overall = _median(everything)
    if overall is None:
        return None
    out = {}
    for cell in _ALL_CELLS:
        value = _median(samples.get(cell, []))
        out[cell] = overall if value is None else value
    return out


def _collect(
    points: Sequence[Any], start: datetime, end: datetime, zone: tzinfo, value_of
) -> dict[Cell, list[tuple[float, int]]]:
    """Weighted values per cell; `value_of(point)` is a float or None."""
    samples: dict[Cell, list[tuple[float, int]]] = {}
    for point, t0, t1 in _intervals(points, start, end):
        value = value_of(point)
        if value is None:
            continue
        for cell, micros in _chunks(t0, t1, zone):
            samples.setdefault(cell, []).append((value, micros))
    return samples


# --- (De)serialisation helpers ----------------------------------------------


def _key(cell: Cell) -> str:
    return f"{int(cell[0])}:{cell[1]}"


def _parse_key(key: Any) -> Cell:
    """Parse "w:h" (w 0 or 1, h 0-23, ASCII digits, no padding) into a cell."""
    match = re.fullmatch(r"([01]):(1?[0-9]|2[0-3])", key) if isinstance(key, str) else None
    if match is None:
        raise ValueError(f"bad cell key {key!r}")
    return match.group(1) == "1", int(match.group(2))


def _read_map(raw: Any, name: str, kind: str) -> dict[Cell, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{name} must be a mapping")
    out: dict[Cell, Any] = {}
    for key, value in raw.items():
        if kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"{name}[{key!r}] must be a bool")
            out[_parse_key(key)] = value
        else:
            number = _finite(value)
            if number is None:
                raise ValueError(f"{name}[{key!r}] must be a finite number")
            out[_parse_key(key)] = number
    if out.keys() != set(_ALL_CELLS):
        raise ValueError(f"{name} must hold exactly the 48 (weekend, hour) cells")
    return out


def _read_time(raw: Any, name: str) -> datetime:
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an ISO date and time") from None
    if not is_aware(value):
        raise ValueError(f"{name} must be time-zone aware")
    return value


def _read_flag(raw: Any, name: str) -> bool:
    if not isinstance(raw, bool):
        raise ValueError(f"{name} must be a bool")
    return raw


def _require_mapping(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("expected a mapping")
    return raw


# --- Thermostat baseline ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class BaselineSchedule:
    """The plain thermostat's cool and heat setpoint per (is_weekend, hour).

    `cool_fallback` / `heat_fallback` say the history had no data for that
    mode, so every cell holds the comfort limit instead.
    """

    cool: dict[Cell, float]
    heat: dict[Cell, float]
    cool_fallback: bool
    heat_fallback: bool
    source_start: datetime
    source_end: datetime

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form; `from_dict` restores it exactly."""
        return {
            "cool": {_key(c): v for c, v in self.cool.items()},
            "heat": {_key(c): v for c, v in self.heat.items()},
            "cool_fallback": self.cool_fallback,
            "heat_fallback": self.heat_fallback,
            "source_start": self.source_start.isoformat(),
            "source_end": self.source_end.isoformat(),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> BaselineSchedule:
        """Restore a schedule; ValueError for anything malformed or partial."""
        data = _require_mapping(raw)
        try:
            return cls(
                cool=_read_map(data["cool"], "cool", "float"),
                heat=_read_map(data["heat"], "heat", "float"),
                cool_fallback=_read_flag(data["cool_fallback"], "cool_fallback"),
                heat_fallback=_read_flag(data["heat_fallback"], "heat_fallback"),
                source_start=_read_time(data["source_start"], "source_start"),
                source_end=_read_time(data["source_end"], "source_end"),
            )
        except KeyError as err:
            raise ValueError(f"missing field {err}") from None


def derive_schedule(
    points: Sequence[SetpointPoint],
    limits: ComfortSettings,
    start: datetime,
    end: datetime,
    zone: tzinfo,
) -> BaselineSchedule:
    """The thermostat's usual cool and heat setpoints, from its history.

    The cool setpoint (`high`) counts while the mode is cool, heat_cool or
    auto; the heat setpoint (`low`) while it is heat, heat_cool or auto. Any
    other mode (off, unavailable, unknown, dry, fan_only, ...) adds nothing,
    nor does a point whose needed value is missing. A cell with no data takes
    that mode's median over all cells; a mode with no data at all takes
    `limits.max_temp` (cool) or `limits.min_temp_awake` (heat) everywhere and
    sets its fallback flag.
    """

    def cool_of(p: SetpointPoint) -> float | None:
        return _finite(p.high) if p.mode in _COOL_MODES else None

    def heat_of(p: SetpointPoint) -> float | None:
        return _finite(p.low) if p.mode in _HEAT_MODES else None

    cool = _cell_medians(_collect(points, start, end, zone, cool_of))
    heat = _cell_medians(_collect(points, start, end, zone, heat_of))
    return BaselineSchedule(
        cool=cool or dict.fromkeys(_ALL_CELLS, float(limits.max_temp)),
        heat=heat or dict.fromkeys(_ALL_CELLS, float(limits.min_temp_awake)),
        cool_fallback=cool is None,
        heat_fallback=heat is None,
        source_start=start,
        source_end=end,
    )


def baseline_step(
    p: ThermalParams,
    t_in: float,
    t_out: float,
    cool_sp: float,
    heat_sp: float,
    mass: float | None = None,
) -> tuple[float, float, float]:
    """One step of the plain thermostat: `(e_cool, e_heat, t_next)`.

    It runs just enough energy to bring the free-running next temperature to
    the setpoint, at most the model's maximum energy per step. A mode whose
    coefficient or maximum energy is missing (None, 0 or not finite) cannot
    run (its coefficient counts as 0), and neither can one whose coefficient
    has the wrong sign. If `t_in`, `t_out`, a setpoint or the free-running
    temperature is not finite, nothing runs and `t_next` is `t_in` exactly as
    given. Cooling is checked before heating (they only both apply to an
    inverted band, where cooling wins). `mass` is the thermostat's own stored
    heat (see `model.predict_step`), or None.
    """
    if not all(_finite(v) is not None for v in (t_in, t_out, cool_sp, heat_sp)):
        return 0.0, 0.0, t_in
    c_cool, max_cool = _finite(p.c_cool), _finite(p.max_cool_kwh)
    c_heat, max_heat = _finite(p.c_heat), _finite(p.max_heat_kwh)
    # An unusable coefficient is 0 in the model, so it can never poison a sum.
    p = replace(p, c_cool=c_cool or 0.0, c_heat=c_heat or 0.0)
    t_free = predict_step(p, t_in, t_out, 0.0, 0.0, mass)
    if not math.isfinite(t_free):
        return 0.0, 0.0, t_in
    e_cool = e_heat = 0.0
    if t_free > cool_sp:
        if c_cool and max_cool:
            e_cool = max(0.0, min(max_cool, (cool_sp - t_free) / c_cool))
    elif t_free < heat_sp and c_heat and max_heat:
        e_heat = max(0.0, min(max_heat, (heat_sp - t_free) / c_heat))
    return e_cool, e_heat, predict_step(p, t_in, t_out, e_cool, e_heat, mass)


# --- Dehumidifier baseline --------------------------------------------------


@dataclass(frozen=True, slots=True)
class DehumSchedule:
    """The plain dehumidifier's target RH (%) and on/off per (is_weekend, hour).

    `on` is True when the unit was on for at least half of that hour's history.
    """

    target: dict[Cell, float]
    on: dict[Cell, bool]
    source_start: datetime
    source_end: datetime

    def to_dict(self) -> dict[str, Any]:
        """JSON-serialisable form; `from_dict` restores it exactly."""
        return {
            "target": {_key(c): v for c, v in self.target.items()},
            "on": {_key(c): v for c, v in self.on.items()},
            "source_start": self.source_start.isoformat(),
            "source_end": self.source_end.isoformat(),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> DehumSchedule:
        """Restore a schedule; ValueError for anything malformed or partial."""
        data = _require_mapping(raw)
        try:
            return cls(
                target=_read_map(data["target"], "target", "float"),
                on=_read_map(data["on"], "on", "bool"),
                source_start=_read_time(data["source_start"], "source_start"),
                source_end=_read_time(data["source_end"], "source_end"),
            )
        except KeyError as err:
            raise ValueError(f"missing field {err}") from None


def derive_dehum_schedule(
    points: Sequence[DehumPoint], start: datetime, end: datetime, zone: tzinfo
) -> DehumSchedule | None:
    """The dehumidifier's usual target and on/off per cell, from its history.

    Points with `on` None add nothing to the on statistic, and points with
    `target` None nothing to the target statistic. A cell with no on data
    takes the overall on/off (on for at least half of all covered time), and
    one with no target data the overall median target. None when either
    statistic has no data at all (without a target the schedule is unusable).
    """
    targets = _cell_medians(
        _collect(points, start, end, zone, lambda p: _finite(p.target))
    )
    fractions = _collect(
        points, start, end, zone, lambda p: None if p.on is None else float(bool(p.on))
    )
    if targets is None or not fractions:
        return None
    on_time = {c: sum(v * w for v, w in pairs) for c, pairs in fractions.items()}
    covered = {c: sum(w for _, w in pairs) for c, pairs in fractions.items()}
    overall_on = 2 * sum(on_time.values()) >= sum(covered.values())
    on = {
        cell: (2 * on_time[cell] >= covered[cell]) if covered.get(cell) else overall_on
        for cell in _ALL_CELLS
    }
    return DehumSchedule(target=targets, on=on, source_start=start, source_end=end)


def baseline_dehum_step(
    hp: HumidityParams | None,
    rh: float,
    t_in: float,
    dew_out: float | None,
    e_cool: float,
    target: float,
    on: bool,
    step_kwh: float,
    unit: str,
) -> tuple[float, float]:
    """One step of the plain dehumidifier: `(e_dehum, rh_next)`.

    It runs a full step (`step_kwh`) when it is `on` and `rh` is above
    `target`, else not at all. `rh_next` is `predict_rh` with that energy and
    the same step's cooling energy `e_cool` (from `baseline_step`); it raises
    ValueError exactly where `predict_rh` does.
    """
    e_dehum = step_kwh if on and rh > target else 0.0
    return e_dehum, predict_rh(hp, rh, t_in, dew_out, e_cool, e_dehum, unit)

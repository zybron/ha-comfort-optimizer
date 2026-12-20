"""Replay recorded Home Assistant history through the comfort optimizer's core.

Fits the thermal and humidity models on the first 70% of the history's days,
then simulates the rest: every 15-minute step it plans with the core planner,
exactly as the integration's coordinator does, and advances a simulated
indoor temperature with the fitted model using the plan's first step. The
report compares the simulated cost with the cost of what the house actually
did over the same steps.

Usage (from the repo root; needs only Python and numpy, not Home Assistant;
on Windows, --tz with an IANA name such as Europe/Amsterdam also needs the
tzdata package, since Windows has no system time zone database):

    py -3.14 tools/replay.py --history history.csv --roles roles.json
        --prices prices.csv --weather weather.csv --unit F
        [--dew dew.csv] [--days N] [--tz Europe/Amsterdam]
        [--settings settings.json] [--single-setpoint] [--min-gap DEG] [--json]

Inputs
------
--history  CSV with the header entity_id,state,last_changed, as exported
           from Home Assistant's History panel (other columns are ignored).
           last_changed is an ISO 8601 time with an offset ("Z", "+00:00",
           "-05:00", ...); rows without an offset are skipped as bad rows.
           The export holds states only, so an attribute series is written
           as rows whose entity_id is "<entity>|<attribute>", for example
           climate.main|current_temperature or climate.main|hvac_action.
           Rows of entity ids that roles.json does not name are skipped and
           counted; so are rows that cannot be parsed. Temperatures must be
           in --unit.
--roles    JSON mapping history entity ids to the core's ResampleRoles keys:
               {
                 "entities": {
                   "climate.demo_main|current_temperature": "t_in",
                   "sensor.demo_bedroom_temperature": "t_in",
                   "sensor.demo_living_humidity": "rh_in",
                   "climate.demo_main|hvac_action": "hvac_action",
                   "sensor.demo_hvac_power": "power",
                   "switch.demo_dehumidifier": "dehum_state"
                 },
                 "power_kind": "W",
                 "rated_kw": 3.0,
                 "dehum_rated_w": 500
               }
           Roles: t_in, rh_in and occupancy may be given to several
           entities; rh_out, hvac_action, power, dehum_state and dehum_power
           to one each. t_in and hvac_action are required. power needs
           power_kind (W, kW, Wh or kWh). rated_kw (HVAC kW while running)
           and dehum_rated_w are optional. t_out and dew_out are not roles
           here: they come from --weather and --dew.
--weather  CSV with the header time,value: the outdoor temperature in --unit.
--dew      Optional CSV time,value: the outdoor dew point in --unit.
--prices   CSV time,value: the electricity price per kWh, a step function
           (each price holds until the next row).
           In all three, time is ISO 8601 with an offset. A value that is
           not a number starts a gap (for prices: until the next number).
--unit     F or C (case-insensitive; a leading degree sign is accepted).
--days     Replay only the last N days of the history.
--tz       The home's IANA time zone, for the comfort schedule (sleep
           hours). Default: the UTC offset of the earliest history row. A
           History panel export writes UTC times ("Z"), which say nothing
           about the home, so then --tz is required (exit 2 without it;
           --tz UTC is accepted).
--settings Optional JSON of comfort settings (ComfortSettings field names,
           temperatures in --unit, times as "HH:MM"); default: the
           integration's defaults for the unit.
--single-setpoint
           Plan for a thermostat with one setpoint (heat or cool) instead of
           a heat/cool range.
--min-gap  The range thermostat's minimum heat/cool gap, in --unit
           (default 2 F, or 1.1 C).
--json     Print the report as JSON instead of text.

Coverage
--------
Weather and prices are never extrapolated. A step is covered when the series
has a row at or before its start and its last row is at or after its end; so
end each file with a row at the end of its range. A held-out step is
simulated only when weather and prices cover it and its whole 36-hour plan
horizon (the integration's forecast window) and the history has a sample for
it; other steps are skipped and counted, and the report says which series
fell short. After a skipped stretch the simulation restarts from the real
indoor temperature (a new segment). Weather and dew are averaged over each
step like any history series; prices are taken at the step start.

Method
------
1. Resample the history (core samples.resample) into 15-minute samples.
2. Fit the thermal and humidity models on the first 70% of whole days.
3. For each held-out step: plan with core planner.plan_zone (the default or
   given comfort settings, their limits per step in the home's time zone, a
   perfect 36-hour forecast from --weather, the prices from --prices, a
   heat/cool range thermostat with --min-gap, or a single setpoint), then advance
   the simulated temperature with core model.predict_step and the plan's
   first-step energy.
4. Report the simulated minutes outside comfort (temperature only; the home
   is taken as always occupied, so no setback), the simulated cost (first-step
   kWh x price), the actual cost (the history's HVAC kWh x price over the
   same steps; the dehumidifier is in neither), the model's 4-hour-ahead RMSE
   on the held-out days (core model.rollout_rmse) and the share of steps per
   plan reason (times folded to HH:MM).

Exit status: 0 when the replay ran, 1 when the models could not be fitted or
no step could be simulated (the report says why), 2 for bad input.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, time, timedelta, timezone, tzinfo
from os import PathLike
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# The integration's `core` package is plain Python (no Home Assistant). Make
# it importable as `core` without importing the integration itself, then take
# the directory off sys.path again so none of the integration's other modules
# (which need Home Assistant) can shadow anything by name.
_INTEGRATION = Path(__file__).resolve().parents[1] / "custom_components" / "comfort_optimizer"
sys.path.insert(0, str(_INTEGRATION))
try:
    import core
    from core.comfort import defaults_for_unit, limits_at, resolve_settings, temp_delta
    from core.humidity import fit_humidity
    from core.model import STEP, fit_thermal, next_mass, predict_step, rollout_rmse, stored_heat
    from core.planner import MAX_MIN_GAP_F, plan_zone
    from core.samples import POWER_KINDS, ResampleRoles, resample
    from core.types import ComfortLimits, ComfortSettings, PlanInput, Sample, ThermalParams
    from core.validation import UNIT_C, UNIT_F, parse_finite_float
finally:
    sys.path.remove(str(_INTEGRATION))
if Path(core.__file__).resolve().parent != _INTEGRATION / "core":
    raise ImportError(f"'core' resolved to {core.__file__}, not the integration's core package")

# The integration's plan horizon (inputs.HORIZON_STEPS: 36 hours).
HORIZON_STEPS = 144
# Its default minimum heat/cool gap (const.DEFAULT_MIN_GAP_F).
DEFAULT_MIN_GAP_F = 2.0
# Share of the whole days the models are fitted on.
FIT_SHARE = 0.7
STEPS_PER_DAY = int(timedelta(days=1) / STEP)
STEP_MINUTES = int(STEP / timedelta(minutes=1))
# Raw-series keys of the --weather and --dew series (never entity ids).
WEATHER_KEY = "replay:weather"
DEW_KEY = "replay:dew"

HISTORY_COLUMNS = ("entity_id", "state", "last_changed")
SERIES_COLUMNS = ("time", "value")
LIST_ROLES = ("t_in", "rh_in", "occupancy")
SINGLE_ROLES = ("rh_out", "hvac_action", "power", "dehum_state", "dehum_power")
FLAG_ROLES = {"t_out": "--weather", "dew_out": "--dew"}
ROLE_OPTIONS = ("power_kind", "rated_kw", "dehum_rated_w")
TIME_SETTINGS = ("sleep_start", "sleep_end", "quiet_start", "quiet_end")
_TIME_OF_DAY = re.compile(r"\b\d{1,2}:\d{2}\b")
_EPS = 1e-9

type RawSeries = list[tuple[datetime, str]]
type Source = str | PathLike[str]


@dataclass(slots=True)
class HistoryStats:
    """What reading the history CSV kept and skipped."""

    rows: int = 0
    bad_rows: int = 0
    unknown_rows: int = 0
    unknown_entities: dict[str, int] = field(default_factory=dict)
    # The UTC offset of the earliest-timed good row, as written (the default
    # zone; of rows with the same earliest time, the first in the file).
    earliest_offset: timedelta | None = None


@dataclass(slots=True)
class ReplayReport:
    """The replay's result. Temperatures in `unit`, costs in price units."""

    unit: str
    tz: str = ""
    # The thermostat the plans are made for.
    supports_range: bool = True
    min_gap: float = 0.0
    history_start: str | None = None
    history_end: str | None = None
    split_at: str | None = None
    fit_days: int = 0
    held_out_days: float = 0.0
    simulated_days: float = 0.0
    fit_ok: bool = False
    # Why the replay stopped early, or None.
    message: str | None = None
    thermal: dict[str, Any] | None = None
    low_confidence: bool | None = None
    humidity_fitted: bool = False
    humidity_fit_rmse: float | None = None
    held_out_rmse: float | None = None
    fit_samples: int = 0
    held_out_samples: int = 0
    steps_simulated: int = 0
    segments: int = 0
    minutes_outside: int = 0
    # Cross-check: the same simulated house, planned without stored heat.
    minutes_outside_simple_plan: int | None = None
    simulated_kwh: float = 0.0
    actual_kwh: float = 0.0
    simulated_cost: float = 0.0
    actual_cost: float = 0.0
    reasons: dict[str, float] = field(default_factory=dict)
    skipped_steps: dict[str, int] = field(default_factory=dict)
    history_rows: int = 0
    history_bad_rows: int = 0
    unknown_entity_rows: int = 0
    unknown_entities: dict[str, int] = field(default_factory=dict)
    weather_bad_rows: int = 0
    price_bad_rows: int = 0
    dew_bad_rows: int = 0
    notes: list[str] = field(default_factory=list)


# --- arguments ---


def parse_unit(text: str) -> str:
    """Return "F" or "C" for F, C or either with a leading degree sign, any case."""
    unit = str(text).strip().upper()
    if unit.startswith("\N{DEGREE SIGN}"):
        unit = unit[1:]
    if unit in ("F", "C"):
        return unit
    shown = str(text).encode("ascii", "replace").decode("ascii")
    raise ValueError(f"unit must be F or C (a leading degree sign is allowed), got {shown!r}")


def _core_unit(letter: str) -> str:
    return UNIT_F if letter == "F" else UNIT_C


# --- CSV input ---


def _parse_time(text: str) -> datetime | None:
    """An ISO 8601 time with an offset, as UTC; None if malformed or naive."""
    try:
        when = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    if when.utcoffset() is None:
        return None
    return when.astimezone(UTC)


def _header(reader: Any, path: Source, columns: tuple[str, ...]) -> list[int]:
    """The indices of `columns` in the CSV's header row."""
    header = [name.strip() for name in next(reader, [])]
    if not set(columns) <= set(header):
        raise ValueError(f"{path}: the CSV needs the header {','.join(columns)}")
    return [header.index(name) for name in columns]


def read_history(path: Source, known: set[str]) -> tuple[dict[str, RawSeries], HistoryStats]:
    """Read a History panel export into raw series for the `known` entity ids.

    Each series is sorted by time, stably (of two rows with the same time the
    later one wins). Blank lines are ignored. Raises ValueError without the
    entity_id,state,last_changed header, OSError if the file cannot be read.
    """
    stats = HistoryStats()
    raw: dict[str, RawSeries] = {}
    unknown: Counter[str] = Counter()
    earliest: datetime | None = None
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        i_entity, i_state, i_time = _header(reader, path, HISTORY_COLUMNS)
        last = max(i_entity, i_state, i_time)
        for row in reader:
            if not row:
                continue
            if len(row) <= last or not row[i_entity].strip():
                stats.bad_rows += 1
                continue
            entity = row[i_entity].strip()
            if entity not in known:
                unknown[entity] += 1
                continue
            text = row[i_time].strip()
            when = _parse_time(text)
            if when is None:
                stats.bad_rows += 1
                continue
            if earliest is None or when < earliest:
                earliest = when
                stats.earliest_offset = datetime.fromisoformat(text).utcoffset()
            raw.setdefault(entity, []).append((when, row[i_state].strip()))
            stats.rows += 1
    for series in raw.values():
        series.sort(key=lambda entry: entry[0])
    stats.unknown_rows = sum(unknown.values())
    stats.unknown_entities = dict(sorted(unknown.items()))
    return raw, stats


def read_series(path: Source) -> tuple[RawSeries, int]:
    """Read a time,value CSV: (rows sorted stably by time, bad row count).

    Values are kept as (stripped) text; a non-numeric value is a gap.
    Raises ValueError without the time,value header, OSError if the file
    cannot be read.
    """
    rows: RawSeries = []
    bad = 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        i_time, i_value = _header(reader, path, SERIES_COLUMNS)
        last = max(i_time, i_value)
        for row in reader:
            if not row:
                continue
            when = _parse_time(row[i_time]) if len(row) > last else None
            if when is None:
                bad += 1
                continue
            rows.append((when, row[i_value].strip()))
    rows.sort(key=lambda entry: entry[0])
    return rows, bad


def _json(source: Source | Mapping[str, Any], label: str) -> Mapping[str, Any]:
    if isinstance(source, Mapping):
        return source
    data = json.loads(Path(source).read_text(encoding="utf-8-sig"))
    if not isinstance(data, Mapping):
        raise ValueError(f"{source}: {label} must be a JSON object")
    return data


def load_roles(data: Mapping[str, Any], unit: str) -> ResampleRoles:
    """Build the ResampleRoles from a roles.json object (see the module docstring).

    t_out is the --weather series; dew_out is left None (run_replay sets it
    with --dew). Raises ValueError for anything not as documented.
    """
    letter = parse_unit(unit)
    extra = set(data) - {"entities", *ROLE_OPTIONS}
    if extra:
        raise ValueError(f"roles.json: unknown key(s): {', '.join(sorted(extra))}")
    entities = data.get("entities")
    if not isinstance(entities, Mapping) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in entities.items()
    ):
        raise ValueError('roles.json: "entities" must map entity ids to role names')
    lists: dict[str, list[str]] = {role: [] for role in LIST_ROLES}
    singles: dict[str, str] = {}
    for entity, role in entities.items():
        if role in FLAG_ROLES:
            raise ValueError(
                f"roles.json: {role} comes from {FLAG_ROLES[role]}, not from an entity ({entity})"
            )
        if role in lists:
            lists[role].append(entity)
        elif role in SINGLE_ROLES:
            if role in singles:
                raise ValueError(f"roles.json: the role {role} is given twice")
            singles[role] = entity
        else:
            known = ", ".join((*LIST_ROLES, *SINGLE_ROLES))
            raise ValueError(f"roles.json: unknown role {role!r} for {entity} (roles: {known})")
    if not lists["t_in"]:
        raise ValueError("roles.json: needs at least one t_in entity")
    if "hvac_action" not in singles:
        raise ValueError("roles.json: needs an hvac_action entity")
    power_kind = data.get("power_kind")
    if "power" in singles and power_kind not in POWER_KINDS:
        raise ValueError(
            f"roles.json: power_kind must be one of {', '.join(POWER_KINDS)} with a power entity"
        )
    numbers: dict[str, float | None] = {}
    for name in ("rated_kw", "dehum_rated_w"):
        value = data.get(name)
        number = None if value is None else parse_finite_float(value)
        if value is not None and (isinstance(value, bool) or number is None or number < 0):
            raise ValueError(f"roles.json: {name} must be a number of at least 0, or null")
        numbers[name] = number
    return ResampleRoles(
        t_in=lists["t_in"],
        rh_in=lists["rh_in"],
        t_out=WEATHER_KEY,
        rh_out=singles.get("rh_out"),
        hvac_action=singles["hvac_action"],
        power=singles.get("power"),
        power_kind=power_kind if "power" in singles else None,
        rated_kw=numbers["rated_kw"],
        dehum_state=singles.get("dehum_state"),
        dehum_power=singles.get("dehum_power"),
        dehum_rated_w=numbers["dehum_rated_w"],
        occupancy=lists["occupancy"],
        unit=_core_unit(letter),
    )


def _settings(source: Source | Mapping[str, Any] | None, unit: str) -> ComfortSettings:
    defaults = defaults_for_unit(unit)
    if source is None:
        return defaults
    values = dict(_json(source, "settings"))
    for name, value in values.items():
        if isinstance(value, str) and name in TIME_SETTINGS:
            values[name] = time.fromisoformat(value)
    return resolve_settings(defaults, values)


def _zone(tz: str | tzinfo | None, earliest_offset: timedelta | None) -> tuple[tzinfo, bool]:
    """The home's time zone, and whether it was defaulted.

    Without `tz` the default is the earliest history row's UTC offset, but a
    zero offset (UTC times, as a History panel export writes them) says
    nothing about the home, so it raises ValueError asking for --tz (an
    explicit "UTC" is accepted).
    """
    if isinstance(tz, tzinfo):
        return tz, False
    if tz:
        try:
            return ZoneInfo(tz), False
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise ValueError(f"unknown time zone {tz!r}") from err
    if not earliest_offset:
        raise ValueError(
            "the history's times are in UTC, so they do not give the home's time zone: "
            "pass --tz (for example --tz Europe/Amsterdam, or --tz UTC if the home "
            "really keeps UTC)"
        )
    return timezone(earliest_offset), True


# --- step series ---


def _min_gap(value: float | None, unit: str) -> float:
    """The thermostat's minimum heat/cool gap in `unit` (default 2 F, converted).

    Raises ValueError unless it is a finite number from 0 to below 10 F
    (converted), the planner's own bounds.
    """
    if value is None:
        return temp_delta(unit, DEFAULT_MIN_GAP_F)
    gap = parse_finite_float(value) if not isinstance(value, bool) else None
    limit = temp_delta(unit, MAX_MIN_GAP_F)
    if gap is None or not 0 <= gap < limit:
        raise ValueError(f"min_gap must be at least 0 and below {limit:g}, got {value!r}")
    return gap


def _floor(when: datetime) -> datetime:
    """`when` (UTC) rounded down to a step boundary."""
    return when - timedelta(
        minutes=when.minute % STEP_MINUTES, seconds=when.second, microseconds=when.microsecond
    )


def _covered(rows: RawSeries, start: datetime, i: int) -> bool:
    """True when `rows` has a row at or before step i's start and its last row
    is at or after the step's end (no extrapolation past the data)."""
    t = start + i * STEP
    return bool(rows) and rows[0][0] <= t and t + STEP <= rows[-1][0]


def _average_track(
    rows: RawSeries, unit: str, start: datetime, count: int
) -> list[float | None]:
    """Per step: the series' time-weighted average, as samples.resample takes it.

    None where the series does not cover the step or has no value in it.
    """
    key = "replay:track"
    # resample needs t_in, t_out and hvac_action keys. The series stands in
    # for both temperatures (t_in must have a value or the step is dropped);
    # hvac_action names a key that is not in the raw data, which resample
    # treats as a series with no value, so no step has any HVAC energy.
    roles = ResampleRoles(t_in=[key], t_out=key, hvac_action="replay:no-action", unit=unit)
    track: list[float | None] = [None] * count
    for s in resample({key: rows}, roles, start, start + count * STEP):
        i = (s.t - start) // STEP
        if _covered(rows, start, i):
            track[i] = s.t_out
    return track


def _price_track(rows: RawSeries, start: datetime, count: int) -> list[float | None]:
    """Per step: the price in force at the step start (a step function).

    None where the prices do not cover the step, or the price in force is not
    a number.
    """
    times = [when for when, _ in rows]
    track: list[float | None] = [None] * count
    for i in range(count):
        if _covered(rows, start, i):
            index = bisect_right(times, start + i * STEP) - 1
            track[i] = parse_finite_float(rows[index][1])
    return track


def _inside(t: float, limits: ComfortLimits) -> bool:
    return limits.min_temp - _EPS <= t <= limits.max_temp + _EPS


def _fold(reason: str) -> str:
    """A plan reason with its clock times folded, so each kind counts once."""
    return _TIME_OF_DAY.sub("HH:MM", reason)


def _thermal_dict(p: ThermalParams) -> dict[str, Any]:
    return {
        "a": p.a,
        "g": p.g,
        "c_cool": p.c_cool,
        "c_heat": p.c_heat,
        "b": p.b,
        "max_cool_kwh": p.max_cool_kwh,
        "max_heat_kwh": p.max_heat_kwh,
        "fit_rmse": p.rmse,
        "n_samples": p.n_samples,
    }


def _span(rows: RawSeries) -> str:
    if not rows:
        return "no rows"
    return f"{rows[0][0].isoformat()} to {rows[-1][0].isoformat()}"


# --- the replay ---


def run_replay(
    history: Source,
    roles: Source | Mapping[str, Any],
    prices: Source,
    weather: Source,
    unit: str,
    days: int | None = None,
    dew: Source | None = None,
    *,
    tz: str | tzinfo | None = None,
    settings: Source | Mapping[str, Any] | None = None,
    single_setpoint: bool = False,
    min_gap: float | None = None,
    cross_check: bool = False,
) -> ReplayReport:
    """Replay the history (see the module docstring) and return the report.

    `history`, `prices`, `weather` and `dew` are CSV paths; `roles` and
    `settings` are JSON paths or already-parsed objects. The thermostat has a
    heat/cool range with a `min_gap` (in `unit`; default 2 F, converted)
    unless `single_setpoint`. With `cross_check` the same house is also
    planned with the model fitted without stored heat. Raises ValueError for invalid input, including
    no `tz` for a history in UTC times (see `_zone`), and OSError for a file
    that cannot be read; a fit that fails for lack of data is reported
    (`fit_ok` False), not raised.
    """
    letter = parse_unit(unit)
    cu = _core_unit(letter)
    gap = _min_gap(min_gap, cu)
    roles_obj = load_roles(_json(roles, "roles"), letter)
    if dew is not None:
        roles_obj = replace(roles_obj, dew_out=DEW_KEY)
    comfort = _settings(settings, cu)
    if days is not None and (isinstance(days, bool) or not isinstance(days, int) or days < 1):
        raise ValueError(f"days must be a whole number of at least 1, got {days!r}")
    known = {*roles_obj.t_in, *roles_obj.rh_in, *roles_obj.occupancy}
    known |= {
        key
        for key in (
            roles_obj.rh_out,
            roles_obj.hvac_action,
            roles_obj.power,
            roles_obj.dehum_state,
            roles_obj.dehum_power,
        )
        if key is not None
    }

    raw, stats = read_history(history, known)
    weather_rows, weather_bad = read_series(weather)
    price_rows, price_bad = read_series(prices)
    dew_rows, dew_bad = read_series(dew) if dew is not None else ([], 0)
    report = ReplayReport(
        unit=letter,
        supports_range=not single_setpoint,
        min_gap=gap,
        history_rows=stats.rows,
        history_bad_rows=stats.bad_rows,
        unknown_entity_rows=stats.unknown_rows,
        unknown_entities=stats.unknown_entities,
        weather_bad_rows=weather_bad,
        price_bad_rows=price_bad,
        dew_bad_rows=dew_bad,
    )
    if not raw:
        report.message = "no usable history rows for the entities in roles.json"
        return report
    zone, defaulted = _zone(tz, stats.earliest_offset)
    report.tz = str(zone)
    if defaulted:
        report.notes.append(
            f"time zone {zone} taken from the earliest history row; pass --tz for the "
            "home's zone (the comfort schedule's sleep hours are local times)"
        )

    start = _floor(min(series[0][0] for series in raw.values()))
    end = _floor(max(series[-1][0] for series in raw.values()))
    if days is not None:
        start = max(start, end - timedelta(days=days))
    n = (end - start) // STEP
    report.history_start, report.history_end = start.isoformat(), end.isoformat()
    series = [("weather", weather_rows), ("prices", price_rows)]
    if dew is not None:
        series.append(("dew", dew_rows))
    for name, rows in series:
        if not (rows and rows[0][0] <= start and end <= rows[-1][0]):
            report.notes.append(
                f"{name} covers {_span(rows)}, not the whole history ({start.isoformat()} "
                f"to {end.isoformat()})"
            )

    # Samples, without any step past the weather (or dew) data: resample
    # carries a series' last value on, which here would be extrapolation.
    count = n + HORIZON_STEPS
    t_out = _average_track(weather_rows, cu, start, count)
    prices_at = _price_track(price_rows, start, count)
    raw[WEATHER_KEY] = weather_rows
    if dew is not None:
        raw[DEW_KEY] = dew_rows
    by_step: dict[int, Sample] = {}
    for s in resample(raw, roles_obj, start, end):
        i = (s.t - start) // STEP
        if t_out[i] is None:
            continue
        if dew is not None and s.dew_out is not None and not _covered(dew_rows, start, i):
            s = replace(s, dew_out=None)
        by_step[i] = s

    fit_steps = int(FIT_SHARE * n / STEPS_PER_DAY) * STEPS_PER_DAY
    split = start + fit_steps * STEP
    report.split_at = split.isoformat()
    report.fit_days = fit_steps // STEPS_PER_DAY
    report.held_out_days = (n - fit_steps) / STEPS_PER_DAY
    fit_samples = [s for i, s in sorted(by_step.items()) if i < fit_steps]
    held = [s for i, s in sorted(by_step.items()) if i >= fit_steps]
    report.fit_samples, report.held_out_samples = len(fit_samples), len(held)

    params = fit_thermal(fit_samples, split, unit=cu)
    if params is None:
        report.message = (
            f"the thermal model could not be fitted: {len(fit_samples)} samples in the "
            f"{report.fit_days} fit day(s), and the fit needs at least 2 days of consecutive "
            "15-minute samples"
        )
        return report
    report.fit_ok = True
    report.thermal = _thermal_dict(params)
    report.low_confidence = params.low_confidence
    hparams = fit_humidity(fit_samples, split, unit=cu)
    report.humidity_fitted = hparams is not None
    report.humidity_fit_rmse = None if hparams is None else hparams.rmse
    if held:
        span_days = max(1, math.ceil(report.held_out_days) + 1)
        report.held_out_rmse = rollout_rmse(params, held, days=span_days)

    common = (comfort, cu, zone, start, fit_steps, n, by_step, t_out, prices_at)
    _simulate(report, params, params, *common)
    if cross_check:
        simple = fit_thermal(fit_samples, split, unit=cu, use_stored_heat=False)
        assert simple is not None  # the same samples already fitted
        other = ReplayReport(
            unit=letter, supports_range=report.supports_range, min_gap=report.min_gap
        )
        _simulate(other, params, simple, *common)
        report.minutes_outside_simple_plan = other.minutes_outside
    for name in ("weather", "prices"):
        if report.skipped_steps.get(name):
            report.notes.append(
                f"{report.skipped_steps[name]} held-out steps skipped: {name} does not cover "
                "the step and its 36 h plan horizon"
            )
    if report.skipped_steps.get("history"):
        report.notes.append(
            f"{report.skipped_steps['history']} held-out steps skipped: no history sample "
            "(no indoor temperature)"
        )
    if report.steps_simulated == 0:
        report.message = "no held-out step could be simulated"
    return report


def _simulate(
    report: ReplayReport,
    params: ThermalParams,
    plan_params: ThermalParams,
    comfort: ComfortSettings,
    unit: str,
    zone: tzinfo,
    start: datetime,
    first: int,
    n: int,
    by_step: Mapping[int, Sample],
    t_out: list[float | None],
    prices_at: list[float | None],
) -> None:
    """Plan and advance every held-out step [first, n); fill in the report.

    `params` is the simulated house; `plan_params` is what the planner knows.
    """
    reasons: Counter[str] = Counter()
    skipped: Counter[str] = Counter()
    t_sim: float | None = None
    prev_mode: str | None = None
    mass = 0.0
    for i in range(first, n):
        window = range(i, i + HORIZON_STEPS)
        if any(t_out[j] is None for j in window):
            why = "weather"
        elif any(prices_at[j] is None for j in window):
            why = "prices"
        elif i not in by_step:
            why = "history"
        else:
            why = None
        if why is not None:
            skipped[why] += 1
            t_sim = None
            continue
        times = [(start + j * STEP).astimezone(zone) for j in window]
        limits = [limits_at(comfort, t) for t in times]
        if t_sim is None:
            # A new segment starts from the real indoor temperature.
            t_sim = by_step[i].t_in
            heat = stored_heat([s for j, s in sorted(by_step.items()) if j <= i])
            mass = t_sim if heat is None else heat
            report.segments += 1
            if not _inside(t_sim, limits[0]):
                report.notes.append(
                    f"the segment from {times[0].isoformat()} starts outside comfort "
                    f"(real indoor temperature {t_sim:.1f})"
                )
        if not _inside(t_sim, limits[0]):
            report.minutes_outside += STEP_MINUTES
        plan = plan_zone(
            PlanInput(
                start=times[0],
                t_in=t_sim,
                params=plan_params,
                mass=mass,
                t_out=[float(t_out[j]) for j in window],  # type: ignore[arg-type]
                prices=[float(prices_at[j]) for j in window],  # type: ignore[arg-type]
                limits=limits,
                unit=unit,
                precondition_limit=comfort.precondition_limit,
                supports_range=report.supports_range,
                min_gap=report.min_gap,
                prev_mode=prev_mode,
            )
        )
        prev_mode = plan.hvac_mode
        step = plan.steps[0]
        price = float(prices_at[i])  # type: ignore[arg-type]
        actual = by_step[i]
        planned_kwh = step.e_cool + step.e_heat
        actual_kwh = actual.e_cool + actual.e_heat
        report.simulated_kwh += planned_kwh
        report.simulated_cost += planned_kwh * price
        report.actual_kwh += actual_kwh
        report.actual_cost += actual_kwh * price
        reasons[_fold(plan.reason)] += 1
        report.steps_simulated += 1
        outdoor = float(t_out[i])  # type: ignore[arg-type]
        t_sim = predict_step(params, t_sim, outdoor, step.e_cool, step.e_heat, mass)
        mass = next_mass(mass, t_sim)
    total = report.steps_simulated
    report.simulated_days = total / STEPS_PER_DAY
    report.reasons = {r: c / total for r, c in reasons.most_common()} if total else {}
    report.skipped_steps = dict(sorted(skipped.items()))


# --- output ---


def _num(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def format_report(r: ReplayReport) -> str:
    """The report as plain ASCII text."""
    lines = [
        f"Comfort optimizer replay (unit {r.unit}, time zone {r.tz or 'n/a'})",
        "Thermostat: "
        + (f"heat/cool range, min gap {r.min_gap:g}" if r.supports_range else "single setpoint"),
        f"History: {r.history_start or 'n/a'} to {r.history_end or 'n/a'}",
        f"Rows: history {r.history_rows} used, {r.history_bad_rows} bad, "
        f"{r.unknown_entity_rows} not in roles.json ({len(r.unknown_entities)} entity ids); "
        f"weather {r.weather_bad_rows} bad; prices {r.price_bad_rows} bad; "
        f"dew {r.dew_bad_rows} bad",
        f"Fit: first {r.fit_days} day(s) to {r.split_at or 'n/a'}, {r.fit_samples} samples; "
        f"held out {r.held_out_days:.2f} day(s), {r.held_out_samples} samples",
    ]
    if not r.fit_ok:
        lines.append(f"STOPPED: {r.message}")
    else:
        p = r.thermal or {}
        lines += [
            f"Thermal model: a={p['a']:.4f} g={p['g']:.4f} c_cool={p['c_cool']:.3f} "
            f"c_heat={p['c_heat']:.3f} b={p['b']:.4f} max_cool_kwh={p['max_cool_kwh']:.3f} "
            f"max_heat_kwh={p['max_heat_kwh']:.3f} fit_rmse={_num(p['fit_rmse'], 3)} "
            f"low_confidence={'yes' if r.low_confidence else 'no'}",
            f"Humidity model: {'fitted' if r.humidity_fitted else 'not fitted'}"
            + (f", fit RMSE {_num(r.humidity_fit_rmse)} %RH" if r.humidity_fitted else ""),
            f"Model RMSE on held-out days (4 h ahead): {_num(r.held_out_rmse, 3)} {r.unit}",
            f"Simulated: {r.steps_simulated} steps ({r.simulated_days:.2f} days) "
            f"in {r.segments} segment(s)",
            f"Minutes outside comfort: {r.minutes_outside}",
            *(
                []
                if r.minutes_outside_simple_plan is None
                else [
                    "Minutes outside comfort, planned without stored heat: "
                    f"{r.minutes_outside_simple_plan}"
                ]
            ),
            f"Simulated cost: {r.simulated_cost:.2f} ({r.simulated_kwh:.1f} kWh)",
            f"Actual cost: {r.actual_cost:.2f} ({r.actual_kwh:.1f} kWh)",
        ]
        if r.message:
            lines.append(f"STOPPED: {r.message}")
        if r.reasons:
            lines.append("Plan reasons:")
            lines += [f"  {share:6.1%}  {reason}" for reason, share in r.reasons.items()]
        if r.skipped_steps:
            skipped = ", ".join(f"{why} {count}" for why, count in r.skipped_steps.items())
            lines.append(f"Skipped held-out steps: {skipped}")
    if r.notes:
        lines.append("Notes:")
        lines += [f"  - {note}" for note in r.notes]
    text = "\n".join(lines)
    return text.encode("ascii", "replace").decode("ascii")


def _json_safe(value: Any) -> Any:
    """`value` with non-finite floats (a diverging model's inf) as None: strict JSON."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    return value


def _unit_arg(text: str) -> str:
    try:
        return parse_unit(text)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from None


def _gap_arg(text: str) -> float:
    gap = parse_finite_float(text)
    if gap is None or gap < 0:
        raise argparse.ArgumentTypeError(f"min gap must be a number of at least 0, got {text!r}")
    return gap


def _days_arg(text: str) -> int:
    try:
        days = int(text)
    except ValueError:
        days = 0
    if days < 1:
        raise argparse.ArgumentTypeError(f"days must be a whole number of at least 1, got {text!r}")
    return days


def build_parser() -> argparse.ArgumentParser:
    """The command-line parser (its help carries the module docstring)."""
    summary, _, details = (__doc__ or "").partition("\n\n")
    parser = argparse.ArgumentParser(
        prog="replay.py",
        description=summary,
        epilog=details,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--history", required=True, help="History panel CSV export")
    parser.add_argument("--roles", required=True, help="roles.json")
    parser.add_argument("--prices", required=True, help="time,value CSV of prices per kWh")
    parser.add_argument("--weather", required=True, help="time,value CSV of outdoor temperature")
    parser.add_argument("--unit", required=True, type=_unit_arg, help="F or C")
    parser.add_argument("--dew", help="time,value CSV of outdoor dew point")
    parser.add_argument("--days", type=_days_arg, help="replay only the last N days")
    parser.add_argument("--tz", help="the home's IANA time zone, e.g. Europe/Amsterdam")
    parser.add_argument("--settings", help="JSON of comfort settings")
    parser.add_argument(
        "--single-setpoint",
        action="store_true",
        help="plan for a single-setpoint thermostat (default: a heat/cool range)",
    )
    parser.add_argument(
        "--min-gap",
        type=_gap_arg,
        help="the range thermostat's minimum heat/cool gap in --unit (default 2 F / 1.1 C)",
    )
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    parser.add_argument(
        "--cross-check",
        action="store_true",
        help="also plan the same house with the model without stored heat",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = run_replay(
            args.history,
            args.roles,
            args.prices,
            args.weather,
            args.unit,
            days=args.days,
            dew=args.dew,
            cross_check=args.cross_check,
            tz=args.tz,
            settings=args.settings,
            single_setpoint=args.single_setpoint,
            min_gap=args.min_gap,
        )
    except (OSError, ValueError) as err:
        print(f"replay.py: error: {err}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(_json_safe(asdict(report)), indent=2))
    else:
        print(format_report(report))
    return 0 if report.fit_ok and report.steps_simulated > 0 else 1


if __name__ == "__main__":
    sys.exit(main())

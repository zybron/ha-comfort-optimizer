"""Comfort rules: unit defaults, per-zone overrides and the limits at a time."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields, replace
from datetime import datetime, time
from typing import Any

from .types import ComfortLimits, ComfortSettings
from .validation import UNIT_C, UNIT_F, check_finite, check_unit, describe, fmt_value

# UNIT_C and UNIT_F are re-exported on purpose, so callers can take the units
# from comfort alongside the defaults that use them.
__all__ = [
    "UNIT_C",
    "UNIT_F",
    "defaults_for_unit",
    "in_window",
    "limits_at",
    "resolve_settings",
    "temp_delta",
]

# How each ComfortSettings field converts from degrees F to degrees C.
_ABSOLUTE_FIELDS = (
    "max_temp",
    "min_temp_awake",
    "min_temp_asleep",
    "unocc_max_temp",
    "unocc_min_temp",
    "precondition_limit",
    "dehum_cool_floor",
)
_DELTA_FIELDS = ("dehum_max_overcool",)
_UNCHANGED_FIELDS = (
    "sleep_start",
    "sleep_end",
    "humidity_goal",
    "unocc_humidity_goal",
    "quiet_start",
    "quiet_end",
)

_HUMIDITY_FIELDS = ("humidity_goal", "unocc_humidity_goal")
_TIME_FIELDS = ("sleep_start", "sleep_end", "quiet_start", "quiet_end")
_NUMBER_FIELDS = _ABSOLUTE_FIELDS + _DELTA_FIELDS + _HUMIDITY_FIELDS

_FIELD_NAMES = frozenset(f.name for f in fields(ComfortSettings))

# Fail at import if a settings field is added without a conversion rule.
if _FIELD_NAMES != frozenset(_ABSOLUTE_FIELDS + _DELTA_FIELDS + _UNCHANGED_FIELDS):
    raise RuntimeError("Every ComfortSettings field needs a unit conversion rule")
if _FIELD_NAMES != frozenset(_NUMBER_FIELDS + _TIME_FIELDS):
    raise RuntimeError("Every ComfortSettings field needs a validation rule")


def _f_to_c(value: float) -> float:
    return round((value - 32) * 5 / 9, 1)


def temp_delta(unit: str, f_delta: float) -> float:
    """Convert a temperature difference given in degrees F to `unit`."""
    check_unit(unit)
    if unit == UNIT_F:
        return f_delta
    return round(f_delta * 5 / 9, 1)


def defaults_for_unit(unit: str) -> ComfortSettings:
    """Return the default comfort settings expressed in `unit`."""
    check_unit(unit)
    f_defaults = ComfortSettings()
    if unit == UNIT_F:
        return f_defaults
    changes: dict[str, Any] = {
        name: _f_to_c(getattr(f_defaults, name)) for name in _ABSOLUTE_FIELDS
    }
    changes.update(
        {name: temp_delta(unit, getattr(f_defaults, name)) for name in _DELTA_FIELDS}
    )
    return replace(f_defaults, **changes)


def resolve_settings(
    home: ComfortSettings, overrides: Mapping[str, Any]
) -> ComfortSettings:
    """Apply zone overrides to the home settings.

    A key that is missing or set to None inherits the home value. Numbers
    are stored as float. Raises ValueError for an unknown key, a temperature
    or humidity value that is not a finite real number (int, float, Decimal,
    Fraction or numpy are accepted; bool and complex are rejected), a time
    field that is not a datetime.time, a humidity goal outside 0-100, or a
    resolved minimum above its maximum.
    """
    unknown = set(overrides) - _FIELD_NAMES
    if unknown:
        raise ValueError(f"Unknown comfort settings: {', '.join(sorted(unknown))}")
    changes: dict[str, Any] = {}
    for key, value in overrides.items():
        if value is None:
            continue
        if key in _TIME_FIELDS:
            if not isinstance(value, time):
                raise ValueError(f"{key} must be a time, got {describe(value)}")
            changes[key] = value
            continue
        changes[key] = check_finite(value, key)
    resolved = replace(home, **changes)
    _check_consistent(resolved)
    return resolved


def _check_consistent(s: ComfortSettings) -> None:
    for low, high in (
        ("min_temp_awake", "max_temp"),
        ("min_temp_asleep", "max_temp"),
        ("unocc_min_temp", "unocc_max_temp"),
    ):
        if getattr(s, low) > getattr(s, high):
            raise ValueError(
                f"{low} ({fmt_value(getattr(s, low))}) is above "
                f"{high} ({fmt_value(getattr(s, high))})"
            )
    for name in _HUMIDITY_FIELDS:
        if not 0 <= getattr(s, name) <= 100:
            raise ValueError(
                f"{name} must be between 0 and 100, got {fmt_value(getattr(s, name))}"
            )


def in_window(local_dt: datetime, start: time, end: time) -> bool:
    """Return True if the wall-clock time of `local_dt` is in [start, end).

    A window whose end is earlier than its start crosses midnight. A window
    with start equal to end is empty. Only the local wall-clock time is used,
    so DST transitions (repeated or skipped hours) need no special handling.

    `local_dt` must be in the home's local time zone, never UTC: the window is
    compared against its wall-clock reading as given.
    """
    t = local_dt.time()
    if start == end:
        return False
    if start < end:
        return start <= t < end
    return t >= start or t < end


def limits_at(
    s: ComfortSettings, local_dt: datetime, occupied: bool = True
) -> ComfortLimits:
    """Return the comfort limits that apply at `local_dt`.

    `local_dt` must be in the home's local time zone, never UTC: the sleep
    window is compared against its wall-clock reading as given.
    """
    if not occupied:
        return ComfortLimits(s.unocc_min_temp, s.unocc_max_temp, s.unocc_humidity_goal)
    asleep = in_window(local_dt, s.sleep_start, s.sleep_end)
    min_temp = s.min_temp_asleep if asleep else s.min_temp_awake
    return ComfortLimits(min_temp, s.max_temp, s.humidity_goal)

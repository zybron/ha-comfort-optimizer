"""Shared validation and formatting helpers for the core modules.

The one home for checks that more than one core module needs: temperature
units, time-zone awareness, real numbers, positive counts and durations,
bools, and how a bad value is shown in an error message. Messages never use
repr(), so they stay plain text and never show wrappers such as
"np.float64(...)" or "Decimal('...')"; a type outside the builtins is named
with its module ("numpy.bool", not "bool").
Standard library only.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, tzinfo
from numbers import Complex, Integral, Number, Real
from typing import Any

UNIT_F = "°F"
UNIT_C = "°C"
# One microsecond, the resolution of datetime arithmetic (shared by the core
# modules that convert times to integer microseconds).
_US = timedelta(microseconds=1)


def check_unit(unit: Any) -> None:
    """Raise ValueError unless `unit` is "°F" or "°C"."""
    if not isinstance(unit, str) or unit not in (UNIT_F, UNIT_C):
        shown = unit if isinstance(unit, str) else f"a value of type {_type_name(unit)}"
        raise ValueError(f"Unsupported temperature unit: {shown}")


def fmt_value(value: float) -> str:
    """Format a caller's numeric value for an error message.

    `.15g` shows values just past a bound in full (100.0000001 stays
    100.0000001, not 100), and float() strips numpy wrappers so messages never
    show "np.float64(...)". nan and inf format as "nan" and "inf".
    """
    return f"{float(value):.15g}"


def is_aware(value: datetime) -> bool:
    """True if `value` (a datetime) has a time zone with a defined offset."""
    return value.tzinfo is not None and value.utcoffset() is not None


def check_aware(value: Any, label: str) -> tzinfo:
    """Return the time zone of `value`; raise unless it is an aware datetime."""
    if not isinstance(value, datetime) or not is_aware(value):
        raise ValueError(f"{label} must be a datetime with a time zone")
    return value.tzinfo


def check_positive_int(value: Any, label: str) -> int:
    """Return `value` as an int; raise unless it is an integer of at least 1.

    Any Integral is accepted (int, numpy integers); bool is rejected.
    """
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 1:
        raise ValueError(f"{label} must be a positive integer, got {describe(value)}")
    return int(value)


def check_positive_timedelta(value: Any, label: str) -> timedelta:
    """Return `value`; raise unless it is a timedelta longer than zero."""
    if not isinstance(value, timedelta) or value <= timedelta(0):
        raise ValueError(f"{label} must be a positive timedelta, got {describe(value)}")
    return value


def check_bool(value: Any, label: str) -> bool:
    """Return `value` as a builtin bool; raise unless it is True or False.

    The builtin bool and numpy's bool are accepted (numpy is recognised by
    its type, without importing it); numbers such as 0 and 1 are not.
    """
    if isinstance(value, bool):
        return value
    kind = type(value)
    if kind.__module__ == "numpy" and kind.__name__ in ("bool", "bool_"):
        return bool(value)
    raise ValueError(f"{label} must be True or False, got {describe(value)}")


def is_real_number(value: Any) -> bool:
    """True for numbers float() can take: not bool, not complex, not str.

    Decimal counts, although it is not registered as numbers.Real.
    """
    return (
        isinstance(value, Number)
        and not isinstance(value, bool)
        and not (isinstance(value, Complex) and not isinstance(value, Real))
    )


def finite_float(value: Any) -> float | None:
    """Return `value` as a finite float, or None if it is not a finite real number."""
    if not is_real_number(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def check_finite(value: Any, label: str) -> float:
    """Return `value` as a float; raise unless it is a finite real number."""
    number = finite_float(value)
    if number is None:
        raise ValueError(f"{label} must be a finite number, got {describe(value)}")
    return number


def parse_finite_float(value: Any) -> float | None:
    """Return a finite float from a real number or a numeric string, or None.

    Strings go through float(), so surrounding whitespace is allowed;
    "unknown", "", "nan", "inf" and the like give None.
    """
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return finite_float(value)


def _type_name(value: Any) -> str:
    """The name of `value`'s type; qualified by its module unless builtin.

    So numpy's bool shows as "numpy.bool", never as the builtin "bool".
    """
    kind = type(value)
    if kind.__module__ == "builtins":
        return kind.__qualname__
    return f"{kind.__module__}.{kind.__qualname__}"


def describe(value: Any) -> str:
    """Describe a bad argument for an error message, without leaking reprs.

    Real numbers show their value, timedeltas their str() ("0:30:00",
    "-1 day, 23:55:00"), and anything else its type (see `_type_name`).
    """
    if value is None:
        return "None"
    if isinstance(value, timedelta):
        return str(value)
    if is_real_number(value):
        try:
            number = float(value)
        except OverflowError:
            return "a number too large for a float"
        except (TypeError, ValueError):
            return f"a value of type {_type_name(value)}"
        # A finite Decimal beyond float range converts to inf instead of raising.
        if math.isinf(number) and value != number:
            return "a number too large for a float"
        return fmt_value(number)
    return f"a value of type {_type_name(value)}"

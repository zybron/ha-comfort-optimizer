"""Psychrometrics: dew point and relative humidity via the Magnus formula.

Temperatures are in the home's unit ("°F" or "°C"). The formula runs in
°C internally and converts at the boundary. Pure Python, standard library only.
"""

from __future__ import annotations

import math

from .validation import UNIT_C, check_unit, fmt_value

# Magnus constants 17.62 and 243.12 C: the Sonntag (1990) form, the WMO standard.
# Fitted over water, roughly -45 to 60 C.
_B = 17.62
_C = 243.12  # °C

# Valid input range for temperatures and dew points, in °C, compared after
# conversion. Floor: -100 °C (-148 °F). Magnus has a pole at -243.12 °C and the
# output is meaningless far below the fit. Ceiling: +100 °C (212 °F); above it
# the F-to-C conversion can overflow to inf, and gamma reaches b (a zero
# divisor in dew_point). A result outside the range is still returned as
# documented; only inputs are checked.
_MIN_VALID_C = -100.0
_MAX_VALID_C = 100.0


def _check_range(value_c: float, label: str, value: float, unit: str) -> None:
    """Raise ValueError unless `value_c` (the converted value) is in the valid range.

    `value` and `unit` are the caller's original input, so the message uses the
    caller's unit and the bounds are shown in that unit too.
    """
    # Written as "not in range" so NaN and inf are rejected too.
    if not _MIN_VALID_C <= value_c <= _MAX_VALID_C:
        lo = round(_from_c(_MIN_VALID_C, unit), 1)
        hi = round(_from_c(_MAX_VALID_C, unit), 1)
        raise ValueError(
            f"{label} must be between {lo:g} and {hi:g} {unit}, got {fmt_value(value)} {unit}"
        )


def _to_c(value: float, unit: str) -> float:
    return value if unit == UNIT_C else (value - 32) * 5 / 9


def _from_c(value: float, unit: str) -> float:
    return value if unit == UNIT_C else value * 9 / 5 + 32


def _gamma(temp_c: float, rh: float) -> float:
    # Subtract logs rather than log(rh / 100): rh / 100 underflows to 0.0 for
    # the smallest subnormal rh, and math.log(0.0) raises.
    return math.log(rh) - math.log(100.0) + _B * temp_c / (_C + temp_c)


def dew_point(temp: float, rh: float, unit: str) -> float:
    """Return the dew point, in `unit`, for air at `temp` and relative humidity `rh` (%).

    Raises ValueError for an unsupported unit, a non-finite temp, a temp outside
    [-100, 100] C, or an rh outside (0, 100]; rh = 0 has no finite dew point.
    """
    check_unit(unit)
    if not math.isfinite(temp):
        raise ValueError(f"Temperature must be finite, got {fmt_value(temp)}")
    if not math.isfinite(rh) or not 0 < rh <= 100:
        raise ValueError(f"Relative humidity must be in (0, 100], got {fmt_value(rh)}")
    temp_c = _to_c(temp, unit)
    _check_range(temp_c, "Temperature", temp, unit)
    gamma = _gamma(temp_c, rh)
    dp_c = _C * gamma / (_B - gamma)
    return _from_c(dp_c, unit)


def rh_at(temp: float, dew_point: float, unit: str) -> float:
    """Return the relative humidity (%) at `temp` for a given dew point, clamped to [0, 100].

    A dew point above `temp` (supersaturated) returns exactly 100.0.
    Raises ValueError for an unsupported unit, a non-finite temp or dew point,
    or a temp or dew point outside [-100, 100] C.
    """
    check_unit(unit)
    if not math.isfinite(temp):
        raise ValueError(f"Temperature must be finite, got {fmt_value(temp)}")
    if not math.isfinite(dew_point):
        raise ValueError(f"Dew point must be finite, got {fmt_value(dew_point)}")
    dp_c = _to_c(dew_point, unit)
    temp_c = _to_c(temp, unit)
    _check_range(dp_c, "Dew point", dew_point, unit)
    _check_range(temp_c, "Temperature", temp, unit)
    # rh = exp(gamma(dp) - gamma(t)) with gamma(x, rh=100%) = b*x/(c+x)
    exponent = _B * dp_c / (_C + dp_c) - _B * temp_c / (_C + temp_c)
    rh = 100.0 * math.exp(exponent)
    return min(100.0, max(0.0, rh))

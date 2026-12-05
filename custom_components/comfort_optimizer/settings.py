"""Turn the stored config into core types.

The config flow stores times as "HH:MM:SS" strings and rate periods as plain
dicts (see const.py); the core works with datetime.time, ComfortSettings and
RatePeriod. These helpers convert between the two, so every reader of the
config uses the same rules.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import time
from typing import Any

from homeassistant.const import UnitOfTemperature
from homeassistant.util import dt as dt_util

from .const import (
    COMFORT_FIELDS,
    COMFORT_TIME_FIELDS,
    CONF_PERIOD_DATE_FROM,
    CONF_PERIOD_DATE_TO,
    CONF_PERIOD_END,
    CONF_PERIOD_NAME,
    CONF_PERIOD_PRICE,
    CONF_PERIOD_START,
    CONF_PERIOD_WEEKDAYS,
)
from .core.comfort import UNIT_C, UNIT_F, defaults_for_unit, resolve_settings
from .core.types import ComfortSettings, RatePeriod

_UNITS = {UnitOfTemperature.FAHRENHEIT: UNIT_F, UnitOfTemperature.CELSIUS: UNIT_C}


def core_unit(ha_unit: str) -> str:
    """Return the core unit (UNIT_F or UNIT_C) for an HA temperature unit.

    Raises ValueError for any other unit (HA's unit systems only use these two).
    """
    try:
        return _UNITS[ha_unit]
    except KeyError:
        raise ValueError(f"Unsupported temperature unit: {ha_unit}") from None


def time_str(value: str | time) -> str:
    """Return a time (or a time string such as "18:00") as "HH:MM:SS".

    Raises ValueError if the value is not a valid time.
    """
    if isinstance(value, str):
        parsed = dt_util.parse_time(value.strip())
        if parsed is None:
            raise ValueError(f"Invalid time: {value}")
        value = parsed
    if not isinstance(value, time):
        raise ValueError(f"Invalid time: {value}")
    return value.strftime("%H:%M:%S")


def comfort_values(config: Mapping[str, Any]) -> dict[str, Any]:
    """Return the comfort settings set in `config`, as core values.

    Keys that are not ComfortSettings fields, and values that are None, are
    left out; time strings become datetime.time. Raises ValueError for an
    invalid time.
    """
    values: dict[str, Any] = {}
    for key in COMFORT_FIELDS:
        value = config.get(key)
        if value is None:
            continue
        if key in COMFORT_TIME_FIELDS and isinstance(value, str):
            value = time.fromisoformat(time_str(value))
        values[key] = value
    return values


def home_settings(config: Mapping[str, Any], unit: str) -> ComfortSettings:
    """Return the home's comfort settings: the unit defaults plus `config`.

    Raises ValueError (from core.comfort.resolve_settings) if they are invalid.
    """
    return resolve_settings(defaults_for_unit(unit), comfort_values(config))


def zone_settings(
    home: ComfortSettings, overrides: Mapping[str, Any]
) -> ComfortSettings:
    """Return a zone's comfort settings: `home` with the zone's overrides.

    Raises ValueError (from core.comfort.resolve_settings) if they are invalid.
    """
    return resolve_settings(home, comfort_values(overrides))


def rate_periods(periods: Iterable[Mapping[str, Any]]) -> list[RatePeriod]:
    """Return the stored rate period dicts as core RatePeriods, in order."""
    return [
        RatePeriod(
            name=p[CONF_PERIOD_NAME],
            price=p[CONF_PERIOD_PRICE],
            weekdays=frozenset(p[CONF_PERIOD_WEEKDAYS]),
            start=time.fromisoformat(p[CONF_PERIOD_START]),
            end=time.fromisoformat(p[CONF_PERIOD_END]),
            date_from=_month_day(p.get(CONF_PERIOD_DATE_FROM)),
            date_to=_month_day(p.get(CONF_PERIOD_DATE_TO)),
        )
        for p in periods
    ]


def _month_day(value: Any) -> tuple[int, int] | None:
    if value is None:
        return None
    month, day = value
    return (int(month), int(day))

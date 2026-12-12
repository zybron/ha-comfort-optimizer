"""The baseline of "Est. saved": a zone's thermostat and dehumidifier history.

`core.baseline` holds the pure math; this module is its Home Assistant side.
It reads the recorder's state history of the zone's climate entity (and
dehumidifier), turns each state into a `SetpointPoint` / `DehumPoint`, and
derives the schedules the zone's own devices followed. The recorder is read as
`history.py` reads it: 10-day chunks, one at a time, on the recorder's executor,
with temperatures converted to the home's unit. Deriving is best-effort and
never raises: without a loaded recorder, on a read error, or with no history
at all it logs one warning and returns None.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from homeassistant.components.recorder import DOMAIN as RECORDER_DOMAIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder import history as recorder_history
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import CONF_CLIMATE, CONF_DEHUMIDIFIER, CONF_UNIT
from .core.baseline import (
    BaselineSchedule,
    DehumPoint,
    DehumSchedule,
    SetpointPoint,
    derive_dehum_schedule,
    derive_schedule,
)
from .core.types import ComfortSettings
from .core.validation import parse_finite_float
from .history import _OVERLAP, CHUNK, to_home_unit

_LOGGER = logging.getLogger(__name__)

# The history window a baseline is derived from.
BASELINE_DAYS = 28
_NO_STATE = (STATE_UNAVAILABLE, STATE_UNKNOWN)
_SINGLE_MODES = ("heat", "cool")


class Baselines(NamedTuple):
    """What the zone's devices did: the thermostat's schedule, the dehumidifier's if any."""

    thermostat: BaselineSchedule
    dehum: DehumSchedule | None


async def async_derive_baselines(
    hass: HomeAssistant,
    home_cfg: Mapping[str, Any],
    zone_cfg: Mapping[str, Any],
    limits: ComfortSettings,
    start: datetime,
    end: datetime,
) -> Baselines | None:
    """Derive the zone's baseline schedules from the history in [start, end].

    None (after one warning) when the thermostat's history cannot be read or
    is empty. The dehumidifier's schedule is None when the zone has none or
    its history is unusable; that only leaves the dehumidifier out.
    """
    climate = zone_cfg[CONF_CLIMATE]
    if RECORDER_DOMAIN not in hass.config.components:
        _LOGGER.warning(
            "The recorder is not loaded; no history to derive the baseline of %s from", climate
        )
        return None
    ha_unit = home_cfg[CONF_UNIT]
    system_unit = hass.config.units.temperature_unit
    zone = dt_util.get_default_time_zone()

    setpoints = await _async_read(
        hass, climate, start, end, lambda state: _setpoint(state, system_unit, ha_unit)
    )
    if not setpoints:
        _LOGGER.warning("No history of %s to derive its baseline from", climate)
        return None
    thermostat = await hass.async_add_executor_job(
        derive_schedule, setpoints, limits, start, end, zone
    )

    dehum: DehumSchedule | None = None
    if dehumidifier := zone_cfg.get(CONF_DEHUMIDIFIER):
        dehum_points = await _async_read(hass, dehumidifier, start, end, _dehum_point)
        if dehum_points:
            dehum = await hass.async_add_executor_job(
                derive_dehum_schedule, dehum_points, start, end, zone
            )
        if dehum is None:
            _LOGGER.warning(
                "No usable history of %s; its baseline is left out of Est. saved", dehumidifier
            )
    return Baselines(thermostat, dehum)


async def _async_read[P: SetpointPoint | DehumPoint](
    hass: HomeAssistant,
    entity_id: str,
    start: datetime,
    end: datetime,
    convert: Callable[[State], P],
) -> list[P] | None:
    """The entity's history in [start, end] as points; None on a read error."""
    points: list[P] = []
    instance = get_instance(hass)
    chunk_start = start
    while chunk_start < end:
        chunk_end = min(chunk_start + CHUNK, end)
        first = chunk_start == start
        query_start = chunk_start if first else chunk_start - _OVERLAP
        try:
            points += await instance.async_add_executor_job(
                _read_chunk, hass, entity_id, query_start, chunk_end, first, convert
            )
        except Exception as err:  # noqa: BLE001 - a baseline must never break the zone
            _LOGGER.warning("Could not read the recorder history of %s: %s", entity_id, err)
            return None
        chunk_start = chunk_end
    return points


def _read_chunk[P: SetpointPoint | DehumPoint](
    hass: HomeAssistant,
    entity_id: str,
    start: datetime,
    end: datetime,
    include_start_time_state: bool,
    convert: Callable[[State], P],
) -> list[P]:
    """One chunk of the entity's states as points. Runs on the recorder's executor."""
    history = recorder_history.get_significant_states(
        hass,
        start,
        end,
        [entity_id],
        include_start_time_state=include_start_time_state,
        significant_changes_only=False,
        no_attributes=False,
    )
    points: list[P] = []
    for state in history.get(entity_id, ()):
        if not isinstance(state, State):
            continue
        point = convert(state)
        # Attribute-only updates repeat a value many times; a held value is
        # the same with or without them.
        if not points or _values(points[-1]) != _values(point):
            points.append(point)
    return points


def _values(point: SetpointPoint | DehumPoint) -> tuple[Any, ...]:
    """A point's content without its time."""
    if isinstance(point, SetpointPoint):
        return point.mode, point.low, point.high
    return point.on, point.target


def _temperature(value: Any, system_unit: str, ha_unit: str) -> float | None:
    number = parse_finite_float(value)
    return None if number is None else to_home_unit(number, system_unit, ha_unit)


def _setpoint(state: State, system_unit: str, ha_unit: str) -> SetpointPoint:
    """The thermostat's point: its hvac mode and setpoints, in the home unit.

    In heat and cool the single temperature when it is there (a range left
    over from another mode is stale), else the range ends; in every other
    mode (heat_cool, auto) the range ends when either is there, else the
    single temperature for both. An unavailable or unknown state, or missing
    values, give a point that `derive_schedule` ignores.
    """
    attrs = state.attributes
    low, high = attrs.get("target_temp_low"), attrs.get("target_temp_high")
    single = attrs.get("temperature")
    if state.state in _SINGLE_MODES and single is not None:
        low = high = single
    elif low is None and high is None:
        low = high = single
    return SetpointPoint(
        t=state.last_updated,
        mode=state.state,
        low=_temperature(low, system_unit, ha_unit),
        high=_temperature(high, system_unit, ha_unit),
    )


def _dehum_point(state: State) -> DehumPoint:
    """The dehumidifier's point: on or off (None while unavailable) and its target RH."""
    on = None if state.state in _NO_STATE else state.state == STATE_ON
    return DehumPoint(
        t=state.last_updated,
        on=on,
        target=parse_finite_float(state.attributes.get("humidity")),
    )


def window_before(end: datetime) -> tuple[datetime, datetime]:
    """The BASELINE_DAYS days ending at `end`: (start, end)."""
    return end - timedelta(days=BASELINE_DAYS), end

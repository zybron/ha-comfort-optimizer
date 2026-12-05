"""Seed a zone's samples from the recorder's state history.

Each role reads one raw series: an entity's state (keyed by its entity_id) or
one of its attributes (keyed "<entity_id>|<attribute>"). Temperatures are
converted to the home's unit and a kW dehumidifier power to W as they are
read; the scaled dehumidifier power has its own key ("<entity_id>|dehum_w"),
so the same sensor can also be the HVAC power, read unscaled. A zone that
combines its temperature sensors by min or max gets one derived t_in series
("t_in|min" or "t_in|max"). History is read in 10-day chunks, one at a time
on the recorder's executor, so memory stays bounded; the chunks are joined
and resampled once with `core.samples.resample`.

`LiveSampler` builds the same samples from live state changes, step by step,
with the same roles and conversions, so a running zone keeps learning without
reading the recorder.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from itertools import islice
from typing import Any

from homeassistant.components.climate import (
    ATTR_CURRENT_HUMIDITY,
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
)
from homeassistant.components.recorder import DOMAIN as RECORDER_DOMAIN
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder import history as recorder_history
from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.components.sensor import UNIT_CONVERTERS
from homeassistant.components.weather import (
    ATTR_WEATHER_DEW_POINT,
    ATTR_WEATHER_HUMIDITY,
    ATTR_WEATHER_TEMPERATURE,
    ATTR_WEATHER_TEMPERATURE_UNIT,
)
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_CLIMATE,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_HUMIDITY_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMP,
    CONF_POWER_SENSOR,
    CONF_RATED_KW,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_UNIT,
    CONF_WEATHER,
    TEMP_COMBINE_MAX,
    TEMP_COMBINE_MEAN,
    TEMP_COMBINE_MIN,
)
from .core.samples import DEFAULT_STEP, POWER_KINDS, ResampleRoles, resample
from .core.types import RawSeries, Sample
from .core.validation import parse_finite_float
from .settings import core_unit

_LOGGER = logging.getLogger(__name__)

CHUNK = timedelta(days=10)
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
# The recorder returns states strictly after a query's start. Later chunks
# start this much early so a state exactly on a chunk boundary is kept.
_OVERLAP = timedelta(microseconds=1)
# resample reads dehumidifier power in W; a kW sensor is scaled to W.
_DEHUM_POWER_SCALE: dict[str, float | None] = {
    UnitOfPower.WATT: None,
    UnitOfPower.KILO_WATT: 1000.0,
}
_DEHUM_W_TAG = "dehum_w"
# A state like this carries no current unit or attributes (a restored entity
# also has none); seeding treats it like no state at all.
_NO_STATE = (STATE_UNAVAILABLE, STATE_UNKNOWN)
_PICKS: dict[str, Callable[[Iterable[float]], float]] = {
    TEMP_COMBINE_MIN: min,
    TEMP_COMBINE_MAX: max,
}


@dataclass(frozen=True, slots=True)
class _Source:
    """One raw series: an entity's state or attribute, maybe a temperature to convert."""

    entity_id: str
    attribute: str | None = None
    # The unit the series' temperatures are in, when they need converting.
    from_unit: str | None = None
    # A factor numeric values are multiplied by (a kW power read as W).
    scale: float | None = None
    # Appended to the key, so a scaled read of a series has a key of its own.
    tag: str | None = None

    @property
    def key(self) -> str:
        return "|".join(p for p in (self.entity_id, self.attribute, self.tag) if p is not None)


@dataclass(frozen=True, slots=True)
class _Combined:
    """A t_in series derived from several sensors by their min or max."""

    key: str
    sources: list[str]
    pick: Callable[[Iterable[float]], float]


class _NotReady(Exception):
    """An entity seeding needs is not known yet; seeding is skipped, not guessed."""


async def async_seed_samples(
    hass: HomeAssistant,
    home_cfg: Mapping[str, Any],
    zone_cfg: Mapping[str, Any],
    days: int = 120,
) -> list[Sample]:
    """Return the zone's samples resampled from the last `days` of recorder history.

    The window ends at the last step boundary before now. Seeding is
    best-effort and never guesses: without a loaded recorder, if a needed
    entity or its unit is not known yet (as at startup), or if reading the
    history fails, this logs one warning and returns [].
    """
    climate = zone_cfg[CONF_CLIMATE]
    if RECORDER_DOMAIN not in hass.config.components:
        _LOGGER.warning("The recorder is not loaded; no history to learn %s from", climate)
        return []

    ha_unit = home_cfg[CONF_UNIT]
    try:
        roles, sources, combined = _plan(hass, home_cfg, zone_cfg, ha_unit)
    except _NotReady as err:
        _LOGGER.warning("Not learning %s from history yet: %s", climate, err)
        return []
    end = _step_floor(dt_util.utcnow())
    start = end - timedelta(days=days)

    raw: dict[str, RawSeries] = {source.key: [] for source in sources}
    instance = get_instance(hass)
    chunk_start = start
    while chunk_start < end:
        chunk_end = min(chunk_start + CHUNK, end)
        first = chunk_start == start
        query_start = chunk_start if first else chunk_start - _OVERLAP
        try:
            chunk = await instance.async_add_executor_job(
                _read_chunk, hass, sources, ha_unit, query_start, chunk_end, first
            )
        except Exception as err:  # noqa: BLE001 - seeding must never break zone setup
            _LOGGER.warning("Could not read recorder history to learn %s from: %s", climate, err)
            return []
        for key, entries in chunk.items():
            _join_chunk(raw[key], entries)
        chunk_start = chunk_end

    # Pure but heavy (up to millions of entries): off the event loop.
    return await hass.async_add_executor_job(
        _combine_and_resample, raw, roles, combined, start, end
    )


def _combine_and_resample(
    raw: dict[str, RawSeries],
    roles: ResampleRoles,
    combined: _Combined | None,
    start: datetime,
    end: datetime,
) -> list[Sample]:
    if combined is not None:
        raw[combined.key] = _combine(raw, combined)
    return resample(raw, roles, start, end)


def _plan(
    hass: HomeAssistant,
    home_cfg: Mapping[str, Any],
    zone_cfg: Mapping[str, Any],
    ha_unit: str,
) -> tuple[ResampleRoles, list[_Source], _Combined | None]:
    """The resample roles, the raw series they read and any combined t_in series.

    Decided from the current states (units, attributes present). Raises
    _NotReady when an entity this needs has no state yet and its unit (or,
    for the climate and weather entities, its attributes) cannot be known.
    """
    climate = zone_cfg[CONF_CLIMATE]
    weather = home_cfg[CONF_WEATHER]
    outdoor_temp = home_cfg.get(CONF_OUTDOOR_TEMP)
    humidity_sensors = list(zone_cfg.get(CONF_HUMIDITY_SENSORS) or [])
    system_unit = hass.config.units.temperature_unit

    sources: dict[str, _Source] = {}

    def add(source: _Source) -> str:
        if source.from_unit == ha_unit:
            source = replace(source, from_unit=None)
        existing = sources.setdefault(source.key, source)
        if existing != source:
            _LOGGER.debug(
                "%s is used by several roles with different scaling; using the first",
                source.key,
            )
        return source.key

    def temp_sensor(entity_id: str) -> str:
        return add(_Source(entity_id, from_unit=_sensor_temp_unit(hass, entity_id, ha_unit)))

    combined = None
    temp_sensors = list(zone_cfg.get(CONF_TEMP_SENSORS) or [])
    if temp_sensors:
        t_in = [temp_sensor(e) for e in temp_sensors]
        mode = zone_cfg.get(CONF_TEMP_COMBINE, TEMP_COMBINE_MEAN)
        if mode in _PICKS:
            # resample averages several t_in keys; min and max need one derived series.
            combined = _Combined(f"t_in|{mode}", list(dict.fromkeys(t_in)), _PICKS[mode])
            t_in = [combined.key]
    else:
        t_in = [add(_Source(climate, ATTR_CURRENT_TEMPERATURE, system_unit))]

    if humidity_sensors:
        rh_in = [add(_Source(e)) for e in humidity_sensors]
    elif ATTR_CURRENT_HUMIDITY in _required_state(hass, climate).attributes:
        rh_in = [add(_Source(climate, ATTR_CURRENT_HUMIDITY))]
    else:
        rh_in = []

    dew_out = None
    if outdoor_temp:
        t_out = temp_sensor(outdoor_temp)
    else:
        weather_state = _required_state(hass, weather)
        weather_unit = weather_state.attributes.get(ATTR_WEATHER_TEMPERATURE_UNIT)
        if weather_unit not in TemperatureConverter.VALID_UNITS:
            weather_unit = system_unit
        t_out = add(_Source(weather, ATTR_WEATHER_TEMPERATURE, weather_unit))
        # Only with the weather's own temperature: next to local sensors
        # resample computes the dew point from t_out and rh_out instead.
        if ATTR_WEATHER_DEW_POINT in weather_state.attributes:
            dew_out = add(_Source(weather, ATTR_WEATHER_DEW_POINT, weather_unit))
    if outdoor_humidity := home_cfg.get(CONF_OUTDOOR_HUMIDITY):
        rh_out = add(_Source(outdoor_humidity))
    else:
        rh_out = add(_Source(weather, ATTR_WEATHER_HUMIDITY))

    power = None
    power_kind = None
    if power_sensor := zone_cfg.get(CONF_POWER_SENSOR):
        unit = _current_unit(hass, power_sensor)
        if unit in POWER_KINDS:
            power, power_kind = add(_Source(power_sensor)), unit
        else:
            _LOGGER.debug(
                "Power sensor %s has unit %s, not W, kW, Wh or kWh; not using it",
                power_sensor,
                unit,
            )

    dehum_power = None
    if dehum_power_sensor := zone_cfg.get(CONF_DEHUM_POWER_SENSOR):
        unit = _current_unit(hass, dehum_power_sensor)
        if unit in _DEHUM_POWER_SCALE:
            scale = _DEHUM_POWER_SCALE[unit]
            # Scaled, it gets a key of its own: the same kW sensor may also be
            # the HVAC power, which is read as it is.
            tag = _DEHUM_W_TAG if scale is not None else None
            dehum_power = add(_Source(dehum_power_sensor, scale=scale, tag=tag))
        else:
            _LOGGER.debug(
                "Dehumidifier power sensor %s has unit %s, not W or kW; not using it",
                dehum_power_sensor,
                unit,
            )

    dehumidifier = zone_cfg.get(CONF_DEHUMIDIFIER)
    roles = ResampleRoles(
        t_in=t_in,
        rh_in=rh_in,
        t_out=t_out,
        dew_out=dew_out,
        rh_out=rh_out,
        hvac_action=add(_Source(climate, ATTR_HVAC_ACTION)),
        power=power,
        power_kind=power_kind,
        rated_kw=zone_cfg.get(CONF_RATED_KW),
        dehum_state=add(_Source(dehumidifier)) if dehumidifier else None,
        dehum_power=dehum_power,
        dehum_rated_w=zone_cfg.get(CONF_DEHUM_RATED_W),
        occupancy=[add(_Source(e)) for e in zone_cfg.get(CONF_OCCUPANCY_SENSORS) or []],
        unit=core_unit(ha_unit),
    )
    return roles, list(sources.values()), combined


def to_home_unit(value: float, from_unit: str | None, ha_unit: str) -> float:
    """A temperature in `from_unit` in the home unit.

    `value` is returned as is when `from_unit` is the home unit, None, or not
    a temperature unit.
    """
    if from_unit in TemperatureConverter.VALID_UNITS and from_unit != ha_unit:
        return TemperatureConverter.convert(value, from_unit, ha_unit)
    return value


def _sensor_temp_unit(hass: HomeAssistant, entity_id: str, ha_unit: str) -> str:
    """A sensor's current temperature unit; the home unit if it has none."""
    unit = _current_unit(hass, entity_id)
    return unit if unit in TemperatureConverter.VALID_UNITS else ha_unit


def _current_unit(hass: HomeAssistant, entity_id: str) -> str | None:
    """A sensor's unit of measurement.

    In order: the unit of its current state, if that is known (a known
    state with no unit gives None); the entity registry's unit; the unit an
    unavailable or unknown state still carries. Raises _NotReady when none
    of these is known.
    """
    state = hass.states.get(entity_id)
    if state is not None and state.state not in _NO_STATE:
        return state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None and (unit := _registry_unit(entry)) is not None:
        return unit
    if state is not None and (unit := state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)) is not None:
        return unit
    raise _NotReady(
        f"{entity_id} has no state yet (or is unavailable or unknown) and its unit is not known"
    )


def _registry_unit(entry: er.RegistryEntry) -> str | None:
    """The unit a sensor shows, as its registry entry tells it.

    As SensorEntity.unit_of_measurement (HA 2026.11): the user's unit
    override, else the unit suggested when the sensor was first registered,
    each only if valid for the device class's converter; else the unit
    stored at registration.
    """
    # SensorEntity checks the integration's device class; a class the user
    # set in the registry plays no part.
    converter = UNIT_CONVERTERS.get(entry.original_device_class)
    if converter is not None:
        for option, key in (
            (SENSOR_DOMAIN, CONF_UNIT_OF_MEASUREMENT),
            (f"{SENSOR_DOMAIN}.private", "suggested_unit_of_measurement"),
        ):
            unit = entry.options.get(option, {}).get(key)
            if unit is not None and unit in converter.VALID_UNITS:
                return unit
    return entry.unit_of_measurement


def _required_state(hass: HomeAssistant, entity_id: str) -> State:
    """The current state of an entity whose attributes seeding reads."""
    state = _known_state(hass, entity_id)
    if state is None:
        raise _NotReady(f"{entity_id} has no state yet (or is unavailable or unknown)")
    return state


def _known_state(hass: HomeAssistant, entity_id: str) -> State | None:
    """The entity's state, or None while it has none or is unavailable or unknown."""
    state = hass.states.get(entity_id)
    if state is None or state.state in _NO_STATE:
        return None
    return state


def _step_floor(when: datetime) -> datetime:
    """`when` rounded down to a step boundary (in UTC)."""
    return _EPOCH + (when - _EPOCH) // DEFAULT_STEP * DEFAULT_STEP


def _read_chunk(
    hass: HomeAssistant,
    sources: list[_Source],
    ha_unit: str,
    start: datetime,
    end: datetime,
    include_start_time_state: bool,
) -> dict[str, RawSeries]:
    """Read one chunk of history as raw series. Runs on the recorder's executor.

    Entities with an attribute series are read with their attributes; the
    others without, which is far cheaper.
    """
    by_entity: dict[str, list[_Source]] = {}
    for source in sources:
        by_entity.setdefault(source.entity_id, []).append(source)
    with_attributes = sorted({s.entity_id for s in sources if s.attribute is not None})
    states_only = sorted(set(by_entity) - set(with_attributes))

    raw: dict[str, RawSeries] = {}
    for entity_ids, no_attributes in ((states_only, True), (with_attributes, False)):
        if not entity_ids:
            continue
        history = recorder_history.get_significant_states(
            hass,
            start,
            end,
            entity_ids,
            include_start_time_state=include_start_time_state,
            significant_changes_only=False,
            no_attributes=no_attributes,
        )
        for entity_id, states in history.items():
            for source in by_entity.get(entity_id, ()):
                raw[source.key] = _extend_changes(
                    [],
                    (
                        (state.last_updated, _value(state, source, ha_unit))
                        for state in states
                        if isinstance(state, State)
                    ),
                )
    return raw


def _join_chunk(series: RawSeries, entries: RawSeries) -> None:
    """Append a chunk's series, already without repeats, to `series`.

    Only the chunk's first entry can repeat the last value; the rest is one
    C-level extend, as this runs on the event loop.
    """
    if entries and series and entries[0][1] == series[-1][1]:
        series.extend(islice(entries, 1, None))
    else:
        series.extend(entries)


def _extend_changes(series: RawSeries, entries: Iterable[tuple[datetime, str]]) -> RawSeries:
    """Append `entries` (in time order) to `series`, skipping repeats of the last value.

    Lossless for resampling: a value holds until the next entry anyway, and
    the gap fill counts from the first of a run of non-numeric states.
    Attribute-only updates repeat a state value many times, so this saves
    much memory. Returns `series`.
    """
    last = series[-1][1] if series else None
    for when, value in entries:
        if value != last:
            series.append((when, value))
            last = value
    return series


def _value(state: State, source: _Source, ha_unit: str) -> str:
    """The series value of one historical state, converted to the home unit."""
    value = state.state if source.attribute is None else state.attributes.get(source.attribute)
    if value is None:
        return STATE_UNKNOWN
    if source.from_unit is not None or source.scale is not None:
        number = parse_finite_float(value)
        if number is not None:
            number = to_home_unit(number, source.from_unit, ha_unit)
            if source.scale is not None:
                number *= source.scale
            return str(number)
    return str(value)


def _combine(raw: Mapping[str, RawSeries], combined: _Combined) -> RawSeries:
    """One series of the min (or max) of several temperature series.

    At every instant where any of them changes, the value is the pick of each
    series' current numeric value; series whose current value is not numeric
    are left out, and with none numeric the value is "unavailable". The
    series are already in the home's unit.
    """
    changes = sorted(
        (
            (when, index, value)
            for index, key in enumerate(combined.sources)
            for when, value in raw.get(key, ())
        ),
        key=lambda change: change[0],
    )
    current: list[float | None] = [None] * len(combined.sources)
    series: RawSeries = []
    for position, (when, index, value) in enumerate(changes):
        current[index] = parse_finite_float(value)
        if position + 1 < len(changes) and changes[position + 1][0] == when:
            continue  # one value per instant, after all of its changes
        numbers = [v for v in current if v is not None]
        series.append((when, str(combined.pick(numbers)) if numbers else STATE_UNAVAILABLE))
    return series


# --- Live sampling ---


def role_entities(home_cfg: Mapping[str, Any], zone_cfg: Mapping[str, Any]) -> list[str]:
    """Every entity a zone's samples may read, each once."""
    ids = [
        zone_cfg[CONF_CLIMATE],
        home_cfg.get(CONF_WEATHER),
        home_cfg.get(CONF_OUTDOOR_TEMP),
        home_cfg.get(CONF_OUTDOOR_HUMIDITY),
        *(zone_cfg.get(CONF_TEMP_SENSORS) or []),
        *(zone_cfg.get(CONF_HUMIDITY_SENSORS) or []),
        zone_cfg.get(CONF_POWER_SENSOR),
        zone_cfg.get(CONF_DEHUMIDIFIER),
        zone_cfg.get(CONF_DEHUM_POWER_SENSOR),
        *(zone_cfg.get(CONF_OCCUPANCY_SENSORS) or []),
    ]
    return list(dict.fromkeys(e for e in ids if e))


class LiveSampler:
    """A zone's samples from live state changes, with the seeding roles.

    `record` keeps every state change of the zone's role entities (see
    `role_entities`); `async_take` resamples the completed steps of a window
    and forgets the states it no longer needs. The roles are worked out
    again on every take, from the current states, exactly as seeding does.
    """

    def __init__(
        self, hass: HomeAssistant, home_cfg: Mapping[str, Any], zone_cfg: Mapping[str, Any]
    ) -> None:
        self._hass = hass
        self._home_cfg = home_cfg
        self._zone_cfg = zone_cfg
        self.entity_ids = role_entities(home_cfg, zone_cfg)
        self._states: dict[str, list[State]] = {}
        for entity_id in self.entity_ids:
            if (state := hass.states.get(entity_id)) is not None:
                self._states[entity_id] = [state]

    def record(self, state: State) -> None:
        """Keep a new state of one of the role entities."""
        if state.entity_id in self.entity_ids:
            self._states.setdefault(state.entity_id, []).append(state)

    async def async_take(self, start: datetime, end: datetime) -> list[Sample]:
        """The samples of the whole steps in [start, end) (UTC step boundaries).

        States older than the one in force at `end` are dropped afterwards,
        on every path (so the kept states stay bounded while sampling is not
        possible). Returns [] while an entity the roles need is not known yet.
        """
        if end <= start:
            return []
        ha_unit = self._home_cfg[CONF_UNIT]
        try:
            roles, sources, combined = _plan(self._hass, self._home_cfg, self._zone_cfg, ha_unit)
            raw: dict[str, RawSeries] = {
                source.key: _extend_changes(
                    [],
                    (
                        (state.last_updated, _value(state, source, ha_unit))
                        for state in self._states.get(source.entity_id, ())
                    ),
                )
                for source in sources
            }
        except _NotReady as err:
            _LOGGER.debug("Not sampling %s yet: %s", self._zone_cfg[CONF_CLIMATE], err)
            return []
        finally:
            self._forget_before(end)
        return await self._hass.async_add_executor_job(
            _combine_and_resample, raw, roles, combined, start, end
        )

    def _forget_before(self, when: datetime) -> None:
        """Drop each entity's states before the one in force at `when`."""
        for entity_id, states in self._states.items():
            keep = 0
            for index, state in enumerate(states):
                if state.last_updated <= when:
                    keep = index
            if keep:
                self._states[entity_id] = states[keep:]

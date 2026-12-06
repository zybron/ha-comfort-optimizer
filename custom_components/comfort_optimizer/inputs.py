"""Reading the live inputs a cycle needs: temperatures, forecast, prices, switches.

Every reader treats a missing, unavailable, unknown or non-numeric state as no
value; none of them raises for bad data. Temperatures are returned in the
home's unit: a sensor is converted from its own unit_of_measurement (no or an
unknown unit: taken as the home's unit, as seeding does), a climate's
current_temperature from HA's system unit, and the weather entity's values
from its temperature_unit attribute.
"""

from __future__ import annotations

import asyncio
import logging
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.climate import ATTR_CURRENT_HUMIDITY, ATTR_CURRENT_TEMPERATURE
from homeassistant.components.weather import (
    ATTR_FORECAST_DEW_POINT,
    ATTR_FORECAST_HUMIDITY,
    ATTR_FORECAST_PRECIPITATION,
    ATTR_FORECAST_PRECIPITATION_PROBABILITY,
    ATTR_FORECAST_TEMP,
    ATTR_FORECAST_TIME,
    ATTR_WEATHER_DEW_POINT,
    ATTR_WEATHER_HUMIDITY,
    ATTR_WEATHER_TEMPERATURE,
    ATTR_WEATHER_TEMPERATURE_UNIT,
)
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_HOME,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_DEFAULT_PRICE,
    CONF_FLAT_PRICE,
    CONF_HUMIDITY_SENSORS,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMP,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_RATE_PERIODS,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_WEATHER,
    PRICE_MODE_FLAT,
    PRICE_MODE_SCHEDULE,
    PRICE_MODE_SENSOR,
    TEMP_COMBINE_MAX,
    TEMP_COMBINE_MIN,
)
from .core.prices import (
    flat_prices,
    parse_forecast_attributes,
    price_series,
    schedule_prices,
)
from .core.types import ForecastPoint, PricePoint
from .core.validation import finite_float, parse_finite_float
from .history import to_home_unit
from .settings import rate_periods

_LOGGER = logging.getLogger(__name__)

STEP = timedelta(minutes=15)
HORIZON_STEPS = 144  # 36 h
# Price points: the horizon plus the hour the start falls in.
PRICE_HOURS = 37
# Schedule and flat points also cover the hour before now's hour, so a step
# sampled just after an hour boundary (13:45, sampled at 14:05) is priced
# from its own hour, not by the fallback from another day.
PRICE_LOOKBACK = timedelta(hours=1)
FORECAST_CACHE = timedelta(minutes=30)
# The longest wait for weather.get_forecasts; a slower answer falls back.
FORECAST_TIMEOUT = 30.0
# A numeric AQI at or below this is "good" (the US AQI's Good band).
AQI_GOOD_MAX = 50.0
_AQI_GOOD_TEXT = frozenset({"good", "excellent", "very good"})
_NO_STATE = (STATE_UNAVAILABLE, STATE_UNKNOWN)


def known_state(hass: HomeAssistant, entity_id: str | None) -> State | None:
    """The entity's state, or None while it is missing, unavailable or unknown."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None or state.state in _NO_STATE:
        return None
    return state


def step_floor(when: datetime) -> datetime:
    """`when` rounded down to a 15-minute boundary, in its own time zone."""
    utc = dt_util.as_utc(when)
    floored = utc - timedelta(
        minutes=utc.minute % 15, seconds=utc.second, microseconds=utc.microsecond
    )
    return floored.astimezone(when.tzinfo)


# --- temperatures and humidity ---


def sensor_temperature(hass: HomeAssistant, entity_id: str | None, ha_unit: str) -> float | None:
    """A temperature sensor's value in the home unit, or None."""
    state = known_state(hass, entity_id)
    if state is None or (value := parse_finite_float(state.state)) is None:
        return None
    return to_home_unit(value, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT), ha_unit)


def climate_temperature(state: State | None, system_unit: str, ha_unit: str) -> float | None:
    """A climate's current_temperature in the home unit, or None."""
    if state is None or state.state in _NO_STATE:
        return None
    value = finite_float(state.attributes.get(ATTR_CURRENT_TEMPERATURE))
    return None if value is None else to_home_unit(value, system_unit, ha_unit)


def combine(values: Iterable[float], mode: str | None) -> float | None:
    """The mean (default), min or max of `values`; None if there are none."""
    numbers = list(values)
    if not numbers:
        return None
    if mode == TEMP_COMBINE_MIN:
        return min(numbers)
    if mode == TEMP_COMBINE_MAX:
        return max(numbers)
    return sum(numbers) / len(numbers)


def zone_temperature(
    hass: HomeAssistant, zone_cfg: Mapping[str, Any], climate: State | None, ha_unit: str
) -> float | None:
    """The zone's indoor temperature now: its sensors combined, else the climate's."""
    sensors = list(zone_cfg.get(CONF_TEMP_SENSORS) or [])
    if not sensors:
        return climate_temperature(climate, hass.config.units.temperature_unit, ha_unit)
    values = (sensor_temperature(hass, e, ha_unit) for e in sensors)
    return combine((v for v in values if v is not None), zone_cfg.get(CONF_TEMP_COMBINE))


def zone_humidity(
    hass: HomeAssistant, zone_cfg: Mapping[str, Any], climate: State | None
) -> float | None:
    """The zone's indoor RH now (%): its sensors' mean, else the climate's."""
    sensors = list(zone_cfg.get(CONF_HUMIDITY_SENSORS) or [])
    if sensors:
        values = [numeric_state(hass, e) for e in sensors]
    elif climate is not None and climate.state not in _NO_STATE:
        values = [finite_float(climate.attributes.get(ATTR_CURRENT_HUMIDITY))]
    else:
        values = []
    return combine((v for v in values if v is not None and 0 <= v <= 100), None)


def numeric_state(hass: HomeAssistant, entity_id: str | None) -> float | None:
    """The entity's state as a finite number, or None."""
    state = known_state(hass, entity_id)
    return None if state is None else parse_finite_float(state.state)


# --- switches and sensors ---


def any_on(hass: HomeAssistant, entity_ids: Iterable[str]) -> bool:
    """True if any of the entities is "on"."""
    return any(
        (state := hass.states.get(e)) is not None and state.state == STATE_ON
        for e in entity_ids
    )


def any_open(hass: HomeAssistant, entity_ids: Sequence[str]) -> bool | None:
    """True if any contact sensor is on, False if all known ones are off.

    None when none of them is known (all missing, unavailable or unknown).
    """
    states = [known_state(hass, e) for e in entity_ids]
    known = [s for s in states if s is not None]
    if not known:
        return None
    return any(s.state == STATE_ON for s in known)


def aqi_good(hass: HomeAssistant, entity_id: str | None) -> bool | None:
    """Whether outdoor air quality is good: True without an AQI sensor.

    A number is good at or below 50; text is good when it says so ("Good",
    "Excellent", "Very good"). None while the sensor's value is unknown.
    """
    if not entity_id:
        return True
    state = known_state(hass, entity_id)
    if state is None:
        return None
    value = parse_finite_float(state.state)
    if value is not None:
        return value <= AQI_GOOD_MAX
    return state.state.strip().lower() in _AQI_GOOD_TEXT


def anyone_home(hass: HomeAssistant, people: Sequence[str]) -> bool:
    """True if any configured person is home; True when none is configured."""
    if not people:
        return True
    return any(
        (state := hass.states.get(p)) is not None and state.state == STATE_HOME for p in people
    )


# --- outdoor and forecast ---


@dataclass(frozen=True, slots=True)
class Outdoor:
    """Outdoor conditions now, in the home unit (None: not known)."""

    temp: float | None
    dew_point: float | None
    humidity: float | None


def outdoor_now(hass: HomeAssistant, home_cfg: Mapping[str, Any], ha_unit: str) -> Outdoor:
    """Outdoor conditions now: the outdoor sensors where set, else the weather entity."""
    weather = known_state(hass, home_cfg.get(CONF_WEATHER))
    weather_unit = _weather_unit(hass, weather)

    def weather_value(attr: str) -> float | None:
        value = None if weather is None else finite_float(weather.attributes.get(attr))
        return None if value is None else to_home_unit(value, weather_unit, ha_unit)

    temp = sensor_temperature(hass, home_cfg.get(CONF_OUTDOOR_TEMP), ha_unit)
    dew = None
    if temp is None:
        temp = weather_value(ATTR_WEATHER_TEMPERATURE)
        dew = weather_value(ATTR_WEATHER_DEW_POINT)
    humidity = numeric_state(hass, home_cfg.get(CONF_OUTDOOR_HUMIDITY))
    if humidity is None and weather is not None:
        humidity = finite_float(weather.attributes.get(ATTR_WEATHER_HUMIDITY))
    return Outdoor(temp, dew, humidity)


def _weather_unit(hass: HomeAssistant, weather: State | None) -> str:
    unit = None if weather is None else weather.attributes.get(ATTR_WEATHER_TEMPERATURE_UNIT)
    if unit in TemperatureConverter.VALID_UNITS:
        return str(unit)
    return hass.config.units.temperature_unit


class ForecastCache:
    """The weather entity's hourly forecast, fetched at most every 30 minutes.

    A failed, empty or timed-out (FORECAST_TIMEOUT) fetch is not cached, so
    the next cycle tries again.
    """

    def __init__(self) -> None:
        self._items: list[Mapping[str, Any]] = []
        self._unit: str | None = None
        self._fetched_at: datetime | None = None

    async def async_get(
        self, hass: HomeAssistant, weather: str | None, now: datetime
    ) -> tuple[list[Mapping[str, Any]], str]:
        """(forecast items, their temperature unit); ([], unit) when unavailable."""
        unit = _weather_unit(hass, hass.states.get(weather) if weather else None)
        if not weather:
            return [], unit
        if self._fetched_at is not None and now - self._fetched_at < FORECAST_CACHE:
            return self._items, self._unit or unit
        try:
            async with asyncio.timeout(FORECAST_TIMEOUT):
                response = await hass.services.async_call(
                    "weather",
                    "get_forecasts",
                    {"entity_id": weather, "type": "hourly"},
                    blocking=True,
                    return_response=True,
                )
        except TimeoutError:
            _LOGGER.debug("The hourly forecast of %s took too long", weather)
            return [], unit
        except Exception as err:  # noqa: BLE001 - a failed forecast falls back
            _LOGGER.debug("Could not get the hourly forecast of %s: %s", weather, err)
            return [], unit
        result = response.get(weather) if isinstance(response, Mapping) else None
        items = result.get("forecast") if isinstance(result, Mapping) else None
        items = [i for i in items if isinstance(i, Mapping)] if isinstance(items, list) else []
        if items:
            self._items, self._unit, self._fetched_at = items, unit, now
        return items, unit


def forecast_points(
    items: Iterable[Mapping[str, Any]], weather_unit: str, ha_unit: str
) -> list[ForecastPoint]:
    """Forecast items as ForecastPoints in the home unit, sorted; bad items skipped."""
    points: dict[datetime, ForecastPoint] = {}
    for item in items:
        when = item.get(ATTR_FORECAST_TIME)
        t = dt_util.parse_datetime(when) if isinstance(when, str) else when
        temp = finite_float(item.get(ATTR_FORECAST_TEMP))
        if not isinstance(t, datetime) or t.tzinfo is None or temp is None:
            continue
        dew = finite_float(item.get(ATTR_FORECAST_DEW_POINT))
        points.setdefault(
            dt_util.as_utc(t),
            ForecastPoint(
                t=dt_util.as_utc(t),
                temp=to_home_unit(temp, weather_unit, ha_unit),
                dew_point=None if dew is None else to_home_unit(dew, weather_unit, ha_unit),
                humidity=finite_float(item.get(ATTR_FORECAST_HUMIDITY)),
                precip_probability=finite_float(
                    item.get(ATTR_FORECAST_PRECIPITATION_PROBABILITY)
                ),
                precipitation=finite_float(item.get(ATTR_FORECAST_PRECIPITATION)),
            ),
        )
    return [points[t] for t in sorted(points)]


def cover_now(
    points: list[ForecastPoint], now: datetime, outdoor: Outdoor
) -> tuple[list[ForecastPoint], bool]:
    """The forecast with a point covering `now`, and whether it fell back.

    If the first point starts after now, a point at now is added from the
    current outdoor conditions (or, without them, a copy of the first point).
    Without any forecast the current outdoor temperature is carried flat
    (fallback True); with neither, [] (fallback True).
    """
    now_utc = dt_util.as_utc(now)
    current = None
    if outdoor.temp is not None:
        current = ForecastPoint(
            now_utc, outdoor.temp, outdoor.dew_point, outdoor.humidity, None, None
        )
    if not points:
        return ([current] if current is not None else []), True
    if points[0].t > now_utc:
        first = points[0]
        if current is None:
            current = ForecastPoint(
                now_utc, first.temp, first.dew_point, first.humidity, None, None
            )
        return [current, *points], False
    return points, False


def temps_at(points: Sequence[ForecastPoint], times: Sequence[datetime]) -> list[float]:
    """The forecast temperature in force at each time (the first point's before it)."""
    starts = [p.t for p in points]
    return [points[max(bisect_right(starts, dt_util.as_utc(t)) - 1, 0)].temp for t in times]


def dews_at(points: Sequence[ForecastPoint], times: Sequence[datetime]) -> list[float | None]:
    """The forecast dew point in force at each time (None where the point has none)."""
    starts = [p.t for p in points]
    return [
        points[max(bisect_right(starts, dt_util.as_utc(t)) - 1, 0)].dew_point for t in times
    ]


# --- prices ---


def price_points(
    hass: HomeAssistant, home_cfg: Mapping[str, Any], now_local: datetime
) -> list[PricePoint]:
    """The configured price source as price points; [] when it gives none.

    A rate schedule gives one point per 15-minute step, each priced at the
    step's start (a period may start inside an hour). Schedule and flat
    points start PRICE_LOOKBACK before now's hour.
    """
    mode = home_cfg.get(CONF_PRICE_MODE)
    if mode == PRICE_MODE_SENSOR:
        return _sensor_points(hass, home_cfg.get(CONF_PRICE_SENSOR), now_local)
    first = now_local - PRICE_LOOKBACK
    hours = PRICE_HOURS + PRICE_LOOKBACK // timedelta(hours=1)
    if mode == PRICE_MODE_SCHEDULE:
        default = finite_float(home_cfg.get(CONF_DEFAULT_PRICE))
        periods = rate_periods(home_cfg.get(CONF_RATE_PERIODS) or [])
        if default is None:
            return []
        return schedule_prices(periods, first, hours, default, step=STEP)
    flat = finite_float(home_cfg.get(CONF_FLAT_PRICE))
    if mode == PRICE_MODE_FLAT and flat is not None:
        return flat_prices(flat, first, hours)
    return []


def with_earlier(earlier: Sequence[PricePoint], points: list[PricePoint]) -> list[PricePoint]:
    """`points`, preceded by the points of `earlier` from the PRICE_LOOKBACK before them.

    For pricing sampled steps: a source whose list now starts at the current
    hour still prices the step just before it from an earlier cycle's list.
    Only that last hour is kept, so the list stays bounded.
    """
    if not points:
        return points
    first = min(p.start for p in points)
    return [p for p in earlier if first - PRICE_LOOKBACK <= p.start < first] + points


def _sensor_points(
    hass: HomeAssistant, entity_id: str | None, now_local: datetime
) -> list[PricePoint]:
    """The sensor's forecast attributes, plus its state as the price now if
    no forecast point covers now. An unavailable sensor gives []."""
    state = known_state(hass, entity_id)
    if state is None:
        return []
    points = parse_forecast_attributes(state.attributes)
    now = parse_finite_float(state.state)
    if now is not None and not any(p.start <= now_local for p in points):
        points.append(PricePoint(step_floor(now_local), now))
    return points


def step_prices(
    points: Sequence[PricePoint], start: datetime, steps: int
) -> tuple[list[float], bool]:
    """(price per step, used_fallback); flat 0.0 (fallback) without points.

    Only a gap before the end of tomorrow (local) is reported: sources
    publish today and tomorrow at most, and the horizon passes tomorrow's end
    every afternoon. Steps after it are still estimated, just not flagged.
    """
    if not points:
        return [0.0] * steps, True
    end_of_tomorrow = dt_util.start_of_local_day(start.date() + timedelta(days=2))
    return price_series(points, start, steps, flag_before=end_of_tomorrow)

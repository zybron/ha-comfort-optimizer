"""Validation and form-input conversion for the home and zone config.

Shared by the config flow and the live controls (websocket commands,
entities), so that every way of changing the config gives the same errors.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant

from .const import (
    COMFORT_FIELDS,
    COMFORT_TIME_FIELDS,
    CONF_AQI_SENSOR,
    CONF_BEDROOM,
    CONF_CLIMATE,
    CONF_DEFAULT_PRICE,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_FAN_CONTROL,
    CONF_FLAT_PRICE,
    CONF_HANDS_OFF,
    CONF_HOME_WINDOW_SENSORS,
    CONF_HUMIDITY_SENSORS,
    CONF_MANUAL_PAUSE_H,
    CONF_MIN_GAP,
    CONF_NAME,
    CONF_NOTIFY_MODE,
    CONF_NOTIFY_SCRIPT,
    CONF_NOTIFY_SERVICES,
    CONF_OCCUPANCY_SENSORS,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMP,
    CONF_OVERRIDES,
    CONF_PEOPLE,
    CONF_POWER_SENSOR,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_RATE_PERIODS,
    CONF_RATED_KW,
    CONF_RECOVERY_MIN,
    CONF_STALE_MIN,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_UNOCC_DELAY_MIN,
    CONF_WEATHER,
    CONF_WINDOW_SENSORS,
    CONF_WINDOW_SUGGESTIONS,
    CONF_WRITE_MIN_CHANGE,
    CONF_WRITE_MIN_INTERVAL_MIN,
    DEFAULT_BEDROOM,
    DEFAULT_MANUAL_PAUSE_H,
    DEFAULT_MIN_GAP_F,
    DEFAULT_NOTIFY_MODE,
    DEFAULT_RECOVERY_MIN,
    DEFAULT_STALE_MIN,
    DEFAULT_TEMP_COMBINE,
    DEFAULT_UNOCC_DELAY_MIN,
    DEFAULT_WRITE_MIN_CHANGE_F,
    DEFAULT_WRITE_MIN_INTERVAL_MIN,
    MIN_GAP_LIMIT_F,
    NOTIFY_MODE_SCRIPT,
    PRICE_MODE_SCHEDULE,
    PRICE_MODE_SENSOR,
    SUBENTRY_ZONE,
)
from .core.comfort import temp_delta
from .core.prices import parse_forecast_attributes
from .settings import home_settings, time_str, zone_settings

# Form sections (flattened away before storing).
SECTION_COMFORT = "comfort"
SECTION_ADVANCED = "advanced"

# States in which an entity may have no attributes to check.
_NOT_READY = frozenset({STATE_UNAVAILABLE, STATE_UNKNOWN})
# Climate HVAC modes that make a zone controllable.
_HEAT_COOL_MODES = frozenset({"heat", "cool", "heat_cool"})

# Home keys holding one entity ID (or None) and lists of entity IDs/services.
_HOME_SINGLE_KEYS = (
    CONF_WEATHER,
    CONF_PRICE_SENSOR,
    CONF_OUTDOOR_TEMP,
    CONF_OUTDOOR_HUMIDITY,
    CONF_AQI_SENSOR,
    CONF_NOTIFY_SCRIPT,
    CONF_FLAT_PRICE,
    CONF_DEFAULT_PRICE,
)
_HOME_LIST_KEYS = (
    CONF_PEOPLE,
    CONF_NOTIFY_SERVICES,
    CONF_HANDS_OFF,
    CONF_HOME_WINDOW_SENSORS,
)
_ZONE_SINGLE_KEYS = (
    CONF_POWER_SENSOR,
    CONF_RATED_KW,
    CONF_DEHUMIDIFIER,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_FAN_CONTROL,
)
_ZONE_LIST_KEYS = (
    CONF_TEMP_SENSORS,
    CONF_HUMIDITY_SENSORS,
    CONF_WINDOW_SENSORS,
    CONF_OCCUPANCY_SENSORS,
)
_ZONE_ADVANCED_KEYS = (
    CONF_WRITE_MIN_CHANGE,
    CONF_WRITE_MIN_INTERVAL_MIN,
    CONF_MANUAL_PAUSE_H,
    CONF_UNOCC_DELAY_MIN,
    CONF_RECOVERY_MIN,
    CONF_STALE_MIN,
)

# Every key of a stored home (without the rate periods, which only their own
# dialog edits) and of a stored zone (without its overrides).
HOME_KEYS = (*_HOME_SINGLE_KEYS, *_HOME_LIST_KEYS, CONF_PRICE_MODE, CONF_NOTIFY_MODE)
ZONE_KEYS = (
    CONF_NAME,
    CONF_CLIMATE,
    CONF_TEMP_COMBINE,
    CONF_BEDROOM,
    CONF_MIN_GAP,
    *_ZONE_SINGLE_KEYS,
    *_ZONE_LIST_KEYS,
    *_ZONE_ADVANCED_KEYS,
)


def is_set(value: Any) -> bool:
    """Whether a form value is filled in (not None, empty list or "")."""
    return value is not None and value != [] and value != ""


# --- Comfort settings ---


def comfort_from_input(values: Mapping[str, Any]) -> dict[str, Any]:
    """The comfort settings set in `values`, times as "HH:MM:SS"."""
    result: dict[str, Any] = {}
    for name in COMFORT_FIELDS:
        value = values.get(name)
        if value is None:
            continue
        result[name] = time_str(value) if name in COMFORT_TIME_FIELDS else value
    return result


# --- Home ---


def empty_home() -> dict[str, Any]:
    """A home config with every key present and nothing set."""
    home: dict[str, Any] = dict.fromkeys(_HOME_SINGLE_KEYS)
    home.update({key: [] for key in _HOME_LIST_KEYS})
    home.update(dict.fromkeys(COMFORT_FIELDS))
    home[CONF_PRICE_MODE] = None
    home[CONF_NOTIFY_MODE] = DEFAULT_NOTIFY_MODE
    home[CONF_RATE_PERIODS] = []
    return home


def home_from_input(
    user_input: Mapping[str, Any], previous: Mapping[str, Any]
) -> dict[str, Any]:
    """The home config from a submitted home form.

    Rate periods and the window suggestions switch are not on the form; they
    are kept from `previous`.
    """
    home = empty_home()
    for key in _HOME_SINGLE_KEYS:
        if is_set(value := user_input.get(key)):
            home[key] = value
    for key in _HOME_LIST_KEYS:
        home[key] = list(user_input.get(key) or [])
    home[CONF_PRICE_MODE] = user_input[CONF_PRICE_MODE]
    home[CONF_NOTIFY_MODE] = user_input[CONF_NOTIFY_MODE]
    home.update(comfort_from_input(user_input.get(SECTION_COMFORT, {})))
    home[CONF_RATE_PERIODS] = list(previous.get(CONF_RATE_PERIODS) or [])
    if CONF_WINDOW_SUGGESTIONS in previous:
        home[CONF_WINDOW_SUGGESTIONS] = previous[CONF_WINDOW_SUGGESTIONS]
    return home


def _price_sensor_error(hass: HomeAssistant, sensor: str) -> str | None:
    """The form error for a price sensor's current state, or None."""
    if (state := hass.states.get(sensor)) is None:
        return "entity_not_found"
    if len(parse_forecast_attributes(state.attributes)) < 2:
        if state.state in _NOT_READY:
            return "entity_unavailable"
        return "price_sensor_no_forecast"
    return None


def validate_home(
    hass: HomeAssistant,
    unit: str,
    home: Mapping[str, Any],
    *,
    check_price_sensor: bool = True,
) -> dict[str, str]:
    """Return the form errors for `home` (rate periods are checked by the flow).

    With `check_price_sensor` False the price sensor's state (presence,
    availability, forecast) is not checked, so a brief gap in an unchanged
    sensor's forecast does not block unrelated edits.
    """
    errors: dict[str, str] = {}
    if hass.states.get(home[CONF_WEATHER]) is None:
        errors[CONF_WEATHER] = "entity_not_found"

    mode = home[CONF_PRICE_MODE]
    if mode == PRICE_MODE_SENSOR:
        sensor = home[CONF_PRICE_SENSOR]
        if sensor is None:
            errors[CONF_PRICE_SENSOR] = "price_sensor_required"
        elif check_price_sensor and (error := _price_sensor_error(hass, sensor)):
            errors[CONF_PRICE_SENSOR] = error
    elif mode == PRICE_MODE_SCHEDULE:
        if home[CONF_DEFAULT_PRICE] is None:
            errors[CONF_DEFAULT_PRICE] = "default_price_required"
    elif home[CONF_FLAT_PRICE] is None:
        errors[CONF_FLAT_PRICE] = "flat_price_required"

    # The notify method is required only when there are people to notify.
    if home[CONF_PEOPLE]:
        if home[CONF_NOTIFY_MODE] == NOTIFY_MODE_SCRIPT:
            if home[CONF_NOTIFY_SCRIPT] is None:
                errors[CONF_NOTIFY_SCRIPT] = "notify_script_required"
        elif not home[CONF_NOTIFY_SERVICES]:
            errors[CONF_NOTIFY_SERVICES] = "notify_services_required"

    try:
        home_settings(home, unit)
    except ValueError:
        errors["base"] = "comfort_invalid"
    return errors


def zone_with_invalid_overrides(
    entry: ConfigEntry, home: Mapping[str, Any], unit: str
) -> str | None:
    """The title of the first zone whose overrides no longer fit `home`.

    `home` must have valid comfort settings (see validate_home).
    """
    settings = home_settings(home, unit)
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_ZONE:
            continue
        try:
            zone_settings(settings, subentry.data.get(CONF_OVERRIDES) or {})
        except ValueError:
            return subentry.title
    return None


# --- Zones ---


def zone_defaults(unit: str) -> dict[str, Any]:
    """The zone settings that have a default (a new zone starts from these)."""
    return {
        CONF_TEMP_COMBINE: DEFAULT_TEMP_COMBINE,
        CONF_BEDROOM: DEFAULT_BEDROOM,
        CONF_MIN_GAP: temp_delta(unit, DEFAULT_MIN_GAP_F),
        CONF_WRITE_MIN_CHANGE: temp_delta(unit, DEFAULT_WRITE_MIN_CHANGE_F),
        CONF_WRITE_MIN_INTERVAL_MIN: DEFAULT_WRITE_MIN_INTERVAL_MIN,
        CONF_MANUAL_PAUSE_H: DEFAULT_MANUAL_PAUSE_H,
        CONF_UNOCC_DELAY_MIN: DEFAULT_UNOCC_DELAY_MIN,
        CONF_RECOVERY_MIN: DEFAULT_RECOVERY_MIN,
        CONF_STALE_MIN: DEFAULT_STALE_MIN,
        CONF_OVERRIDES: {},
    }


def zone_from_input(
    user_input: Mapping[str, Any], overrides: Mapping[str, Any]
) -> dict[str, Any]:
    """The zone config from a submitted zone form, keeping `overrides`."""
    zone: dict[str, Any] = {
        CONF_NAME: user_input[CONF_NAME].strip(),
        CONF_CLIMATE: user_input[CONF_CLIMATE],
        CONF_TEMP_COMBINE: user_input[CONF_TEMP_COMBINE],
        CONF_BEDROOM: user_input[CONF_BEDROOM],
        CONF_MIN_GAP: user_input[CONF_MIN_GAP],
    }
    for key in _ZONE_SINGLE_KEYS:
        value = user_input.get(key)
        zone[key] = value if is_set(value) else None
    for key in _ZONE_LIST_KEYS:
        zone[key] = list(user_input.get(key) or [])
    advanced = user_input[SECTION_ADVANCED]
    for key in _ZONE_ADVANCED_KEYS:
        zone[key] = advanced[key]
    zone[CONF_OVERRIDES] = dict(overrides)
    return zone


def validate_zone(
    hass: HomeAssistant,
    unit: str,
    zone: Mapping[str, Any],
    entry: ConfigEntry,
    own_id: str | None,
) -> dict[str, str]:
    """Return the form errors for `zone`; `own_id` is its subentry, if any."""
    errors: dict[str, str] = {}
    name = zone[CONF_NAME]
    if not name:
        errors[CONF_NAME] = "name_required"
    elif any(
        subentry.subentry_type == SUBENTRY_ZONE
        and subentry.subentry_id != own_id
        and str(subentry.data.get(CONF_NAME, subentry.title)).strip().casefold()
        == name.casefold()
        for subentry in entry.subentries.values()
    ):
        errors[CONF_NAME] = "name_taken"

    state = hass.states.get(zone[CONF_CLIMATE])
    if state is None:
        errors[CONF_CLIMATE] = "entity_not_found"
    else:
        modes = state.attributes.get("hvac_modes")
        if not isinstance(modes, (list, tuple)) or not _HEAT_COOL_MODES.intersection(
            modes
        ):
            # Without its attributes (unavailable) the modes are unknown.
            errors[CONF_CLIMATE] = (
                "entity_unavailable"
                if state.state in _NOT_READY and modes is None
                else "climate_no_heat_cool"
            )

    if zone[CONF_POWER_SENSOR] is None and zone[CONF_RATED_KW] is None:
        errors[CONF_RATED_KW] = "rated_kw_required"
    if (
        zone[CONF_DEHUMIDIFIER] is not None
        and zone[CONF_DEHUM_POWER_SENSOR] is None
        and zone[CONF_DEHUM_RATED_W] is None
    ):
        errors[CONF_DEHUM_RATED_W] = "dehum_rated_w_required"
    # The planner rejects a gap of 10 F (or its C equivalent) or more.
    if not 0 <= zone[CONF_MIN_GAP] < temp_delta(unit, MIN_GAP_LIMIT_F):
        errors[CONF_MIN_GAP] = "min_gap_invalid"
    return errors

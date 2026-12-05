"""Config flow for Comfort Optimizer.

- The home is the config entry, one per Home Assistant instance. Its config
  lives in the entry options (every home key always present), so the options
  flow edits it in place; entry.data holds only the temperature unit the
  stored values are in.
- Zones are config subentries of type "zone", added and reconfigured here.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any, override

import probatio
from homeassistant import data_entry_flow
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.field_visibility import ConditionOperator, FieldCondition
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TimeSelector,
)

from .const import (
    COMFORT_DELTA_FIELDS,
    COMFORT_FIELDS,
    COMFORT_HUMIDITY_FIELDS,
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
    CONF_PERIOD_DATE_FROM,
    CONF_PERIOD_DATE_TO,
    CONF_PERIOD_END,
    CONF_PERIOD_NAME,
    CONF_PERIOD_PRICE,
    CONF_PERIOD_START,
    CONF_PERIOD_WEEKDAYS,
    CONF_POWER_SENSOR,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_RATE_PERIODS,
    CONF_RATED_KW,
    CONF_RECOVERY_MIN,
    CONF_STALE_MIN,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_UNIT,
    CONF_UNOCC_DELAY_MIN,
    CONF_WEATHER,
    CONF_WINDOW_SENSORS,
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
    DOMAIN,
    MIN_GAP_LIMIT_F,
    NOTIFY_MODE_SCRIPT,
    NOTIFY_MODE_SERVICES,
    NOTIFY_MODES,
    PRICE_MODE_FLAT,
    PRICE_MODE_SCHEDULE,
    PRICE_MODE_SENSOR,
    PRICE_MODES,
    SUBENTRY_ZONE,
    TEMP_COMBINES,
    TITLE,
)
from .core.comfort import UNIT_F, defaults_for_unit, temp_delta
from .core.prices import parse_forecast_attributes
from .settings import core_unit, home_settings, time_str, zone_settings

# Form sections (flattened away before storing).
SECTION_COMFORT = "comfort"
SECTION_ADVANCED = "advanced"

# Rate period form fields that are not stored as such.
FROM_MONTH = "from_month"
FROM_DAY = "from_day"
TO_MONTH = "to_month"
TO_DAY = "to_day"
# Remove-period form field: the index of the period, as a string.
REMOVE_PERIOD = "period"

# States in which an entity may have no attributes to check.
_NOT_READY = frozenset({STATE_UNAVAILABLE, STATE_UNKNOWN})
# Climate HVAC modes that make a zone controllable.
_HEAT_COOL_MODES = frozenset({"heat", "cool", "heat_cool"})
# Notify services that are not a per-target service (send_message needs an
# entity_id), so they are not offered.
_NOTIFY_EXCLUDED = frozenset({"send_message"})
_WEEKDAYS = [str(day) for day in range(7)]  # 0 = Monday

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

# Entity selector filters.
_TEMPERATURE = {"domain": "sensor", "device_class": "temperature"}
_HUMIDITY = {"domain": "sensor", "device_class": "humidity"}
_POWER_OR_ENERGY = {"domain": "sensor", "device_class": ["power", "energy"]}
_WINDOW = {"domain": "binary_sensor", "device_class": ["door", "window", "opening"]}
_OCCUPANCY = {
    "domain": "binary_sensor",
    "device_class": ["occupancy", "presence", "motion"],
}


# --- Schema building blocks ---


def _is_set(value: Any) -> bool:
    return value is not None and value != [] and value != ""


def _optional(
    key: str,
    current: Mapping[str, Any],
    visible: FieldCondition | list[FieldCondition] | None = None,
) -> data_entry_flow.Optional:
    """An optional field, pre-filled with its current value (if any).

    A suggested value (not a default) so that the user can clear it.
    """
    kwargs: dict[str, Any] = {}
    if _is_set(value := current.get(key)):
        kwargs["description"] = {"suggested_value": value}
    return data_entry_flow.Optional(key, visible=visible, **kwargs)


def _required(key: str, default: Any = None) -> probatio.Required:
    """A required field, defaulting to `default` unless it is None."""
    if default is None:
        return probatio.Required(key)
    return probatio.Required(key, default=default)


def _entity(*filters: Mapping[str, Any], multiple: bool = False) -> EntitySelector:
    return EntitySelector(
        EntitySelectorConfig(filter=[dict(f) for f in filters], multiple=multiple)
    )


def _select(options: Iterable[str], translation_key: str) -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=list(options),
            translation_key=translation_key,
            mode=SelectSelectorMode.LIST,
        )
    )


def _number(
    *,
    unit: str | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    step: float | str = "any",
) -> NumberSelector:
    config = NumberSelectorConfig(mode=NumberSelectorMode.BOX, step=step)
    if unit is not None:
        config["unit_of_measurement"] = unit
    if minimum is not None:
        config["min"] = minimum
    if maximum is not None:
        config["max"] = maximum
    return NumberSelector(config)


def _unit_label(unit: str) -> str:
    """The temperature unit as shown in forms: plain ASCII "F" or "C"."""
    return "F" if unit == UNIT_F else "C"


def _price() -> NumberSelector:
    return _number(minimum=0)


def _is_on(field: str, value: str) -> FieldCondition:
    return {"field": field, "value": value}


def _exists(field: str) -> FieldCondition:
    return {"field": field, "operator": ConditionOperator.EXISTS}


def _not_exists(field: str) -> FieldCondition:
    return {"field": field, "operator": ConditionOperator.NOT_EXISTS}


# --- Comfort settings ---


def _comfort_defaults(unit: str) -> dict[str, Any]:
    """The unit's default comfort settings, as stored (times as strings)."""
    defaults = defaults_for_unit(unit)
    values: dict[str, Any] = {}
    for name in COMFORT_FIELDS:
        value = getattr(defaults, name)
        values[name] = time_str(value) if name in COMFORT_TIME_FIELDS else value
    return values


def _comfort_selector(name: str, unit: str) -> Any:
    if name in COMFORT_TIME_FIELDS:
        return TimeSelector()
    if name in COMFORT_HUMIDITY_FIELDS:
        # Range-checked by resolve_settings (comfort_invalid).
        return _number(unit="%", step=1)
    if name in COMFORT_DELTA_FIELDS:
        return _number(unit=_unit_label(unit), minimum=0, step=0.1)
    return _number(unit=_unit_label(unit), step=0.1)


def _comfort_schema(
    unit: str, current: Mapping[str, Any], *, overrides: bool = False
) -> probatio.Schema:
    """Every comfort setting: required with a default (home), or optional
    and blank meaning "use the home's value" (zone overrides)."""
    defaults = _comfort_defaults(unit)
    schema: dict[Any, Any] = {}
    for name in COMFORT_FIELDS:
        if overrides:
            marker: Any = _optional(name, current)
        else:
            value = current.get(name)
            marker = _required(name, defaults[name] if value is None else value)
        schema[marker] = _comfort_selector(name, unit)
    return probatio.Schema(schema)


def _comfort_from_input(values: Mapping[str, Any]) -> dict[str, Any]:
    """The comfort settings set in `values`, times as "HH:MM:SS"."""
    result: dict[str, Any] = {}
    for name in COMFORT_FIELDS:
        value = values.get(name)
        if value is None:
            continue
        result[name] = time_str(value) if name in COMFORT_TIME_FIELDS else value
    return result


# --- Home ---


def _empty_home() -> dict[str, Any]:
    home: dict[str, Any] = dict.fromkeys(_HOME_SINGLE_KEYS)
    home.update({key: [] for key in _HOME_LIST_KEYS})
    home.update(dict.fromkeys(COMFORT_FIELDS))
    home[CONF_PRICE_MODE] = None
    home[CONF_NOTIFY_MODE] = DEFAULT_NOTIFY_MODE
    home[CONF_RATE_PERIODS] = []
    return home


def _stored_home(entry: ConfigEntry) -> dict[str, Any]:
    """The home config of `entry`, with every key present."""
    home = _empty_home()
    home.update(entry.options)
    return home


def _notify_service_options(hass: HomeAssistant, current: Iterable[str]) -> list[str]:
    services = {
        f"notify.{name}"
        for name in hass.services.async_services_for_domain("notify")
        if name not in _NOTIFY_EXCLUDED
    }
    # Keep configured services selectable even if not registered right now.
    services.update(current)
    return sorted(services)


def _home_schema(
    hass: HomeAssistant,
    unit: str,
    current: Mapping[str, Any],
    *,
    show_comfort: bool = False,
) -> probatio.Schema:
    return probatio.Schema(
        {
            _required(CONF_WEATHER, current.get(CONF_WEATHER)): _entity(
                {"domain": "weather"}
            ),
            _required(CONF_PRICE_MODE, current.get(CONF_PRICE_MODE)): _select(
                PRICE_MODES, CONF_PRICE_MODE
            ),
            _optional(
                CONF_PRICE_SENSOR,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_SENSOR),
            ): _entity({"domain": "sensor"}),
            _optional(
                CONF_DEFAULT_PRICE,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_SCHEDULE),
            ): _price(),
            _optional(
                CONF_FLAT_PRICE,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_FLAT),
            ): _price(),
            _optional(CONF_OUTDOOR_TEMP, current): _entity(_TEMPERATURE),
            _optional(CONF_OUTDOOR_HUMIDITY, current): _entity(_HUMIDITY),
            _optional(CONF_AQI_SENSOR, current): _entity({"domain": "sensor"}),
            _optional(CONF_PEOPLE, current): _entity(
                {"domain": "person"}, multiple=True
            ),
            _required(
                CONF_NOTIFY_MODE, current.get(CONF_NOTIFY_MODE) or DEFAULT_NOTIFY_MODE
            ): _select(NOTIFY_MODES, CONF_NOTIFY_MODE),
            _optional(
                CONF_NOTIFY_SCRIPT,
                current,
                visible=_is_on(CONF_NOTIFY_MODE, NOTIFY_MODE_SCRIPT),
            ): _entity({"domain": "script"}),
            _optional(
                CONF_NOTIFY_SERVICES,
                current,
                visible=_is_on(CONF_NOTIFY_MODE, NOTIFY_MODE_SERVICES),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=_notify_service_options(
                        hass, current.get(CONF_NOTIFY_SERVICES) or []
                    ),
                    multiple=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            _optional(CONF_HANDS_OFF, current): _entity(
                {"domain": ["input_boolean", "switch", "binary_sensor"]},
                multiple=True,
            ),
            _optional(CONF_HOME_WINDOW_SENSORS, current): _entity(
                _WINDOW, multiple=True
            ),
            probatio.Required(SECTION_COMFORT): section(
                _comfort_schema(unit, current), {"collapsed": not show_comfort}
            ),
        }
    )


def _home_from_input(
    user_input: Mapping[str, Any], previous: Mapping[str, Any]
) -> dict[str, Any]:
    """The home config from a submitted home form.

    Rate periods are not on the form; they are kept from `previous`.
    """
    home = _empty_home()
    for key in _HOME_SINGLE_KEYS:
        if _is_set(value := user_input.get(key)):
            home[key] = value
    for key in _HOME_LIST_KEYS:
        home[key] = list(user_input.get(key) or [])
    home[CONF_PRICE_MODE] = user_input[CONF_PRICE_MODE]
    home[CONF_NOTIFY_MODE] = user_input[CONF_NOTIFY_MODE]
    home.update(_comfort_from_input(user_input.get(SECTION_COMFORT, {})))
    home[CONF_RATE_PERIODS] = list(previous.get(CONF_RATE_PERIODS) or [])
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


def _validate_home(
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


def _zone_with_invalid_overrides(
    entry: ConfigEntry, home: Mapping[str, Any], unit: str
) -> str | None:
    """The title of the first zone whose overrides no longer fit `home`.

    `home` must have valid comfort settings (see _validate_home).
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


# --- Rate periods ---

_RATE_PERIOD_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_PERIOD_NAME): TextSelector(),
        probatio.Required(CONF_PERIOD_PRICE): _price(),
        probatio.Required(CONF_PERIOD_WEEKDAYS, default=_WEEKDAYS): SelectSelector(
            SelectSelectorConfig(
                options=_WEEKDAYS,
                multiple=True,
                translation_key="weekday",
                mode=SelectSelectorMode.LIST,
            )
        ),
        probatio.Required(CONF_PERIOD_START): TimeSelector(),
        probatio.Required(CONF_PERIOD_END): TimeSelector(),
        probatio.Optional(FROM_MONTH): _number(minimum=1, maximum=12, step=1),
        probatio.Optional(FROM_DAY): _number(minimum=1, maximum=31, step=1),
        probatio.Optional(TO_MONTH): _number(minimum=1, maximum=12, step=1),
        probatio.Optional(TO_DAY): _number(minimum=1, maximum=31, step=1),
    }
)

_INVALID_DATE = object()


def _month_day(month: float | None, day: float | None) -> Any:
    """[month, day], None when both are blank, or _INVALID_DATE."""
    if month is None and day is None:
        return None
    if month is None or day is None:
        return _INVALID_DATE
    if not (float(month).is_integer() and float(day).is_integer()):
        return _INVALID_DATE
    try:
        date(2000, int(month), int(day))  # a leap year, so Feb 29 is allowed
    except ValueError:
        return _INVALID_DATE
    return [int(month), int(day)]


def _rate_period_from_input(
    user_input: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    """The rate period dict from the add-period form, and any form errors."""
    errors: dict[str, str] = {}
    name = user_input[CONF_PERIOD_NAME].strip()
    if not name:
        errors[CONF_PERIOD_NAME] = "name_required"
    weekdays = sorted({int(day) for day in user_input[CONF_PERIOD_WEEKDAYS]})
    if not weekdays:
        errors[CONF_PERIOD_WEEKDAYS] = "weekdays_required"
    start = time_str(user_input[CONF_PERIOD_START])
    end = time_str(user_input[CONF_PERIOD_END])
    date_from = _month_day(user_input.get(FROM_MONTH), user_input.get(FROM_DAY))
    date_to = _month_day(user_input.get(TO_MONTH), user_input.get(TO_DAY))
    if date_from is _INVALID_DATE or date_to is _INVALID_DATE:
        errors["base"] = "date_invalid"
    elif start == end:
        errors["base"] = "period_empty"
    period = {
        CONF_PERIOD_NAME: name,
        CONF_PERIOD_PRICE: user_input[CONF_PERIOD_PRICE],
        CONF_PERIOD_WEEKDAYS: weekdays,
        CONF_PERIOD_START: start,
        CONF_PERIOD_END: end,
        CONF_PERIOD_DATE_FROM: date_from,
        CONF_PERIOD_DATE_TO: date_to,
    }
    return period, errors


def _period_label(period: Mapping[str, Any]) -> str:
    return (
        f"{period[CONF_PERIOD_NAME]}: {period[CONF_PERIOD_START][:5]}"
        f"-{period[CONF_PERIOD_END][:5]}, {period[CONF_PERIOD_PRICE]:g}"
    )


class _RatePeriodStepMixin:
    """The add_rate_period step, shared by the config and options flows.

    The flow provides `_rate_period_home` (the home the period is added to)
    and `_async_save_home` (finish the flow with the updated home).
    """

    def _rate_period_home(self) -> dict[str, Any]:
        raise NotImplementedError

    def _async_save_home(self, home: dict[str, Any]) -> Any:
        raise NotImplementedError

    async def async_step_add_rate_period(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        """Add one rate period."""
        flow: data_entry_flow.FlowHandler = self  # type: ignore[assignment]
        errors: dict[str, str] = {}
        schema = _RATE_PERIOD_SCHEMA
        if user_input is not None:
            period, errors = _rate_period_from_input(user_input)
            if not errors:
                home = self._rate_period_home()
                periods = [*home[CONF_RATE_PERIODS], period]
                return self._async_save_home({**home, CONF_RATE_PERIODS: periods})
            schema = flow.add_suggested_values_to_schema(schema, user_input)
        return flow.async_show_form(
            step_id="add_rate_period", data_schema=schema, errors=errors
        )


# --- Home config flow ---


class ComfortOptimizerConfigFlow(_RatePeriodStepMixin, ConfigFlow, domain=DOMAIN):
    """Create the home."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._home: dict[str, Any] = {}
        self._unit = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the home options flow."""
        return ComfortOptimizerOptionsFlow()

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Zones are subentries of the home."""
        return {SUBENTRY_ZONE: ZoneSubentryFlow}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The home's roles, prices, notifications and comfort settings."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        unit = core_unit(self.hass.config.units.temperature_unit)
        errors: dict[str, str] = {}
        current: dict[str, Any] = {}
        if user_input is not None:
            home = _home_from_input(user_input, {})
            errors = _validate_home(self.hass, unit, home)
            if not errors:
                self._home = home
                self._unit = unit
                if home[CONF_PRICE_MODE] == PRICE_MODE_SCHEDULE:
                    return await self.async_step_add_rate_period()
                return self._async_save_home(home)
            current = home
        return self.async_show_form(
            step_id="user",
            data_schema=_home_schema(
                self.hass, unit, current, show_comfort="base" in errors
            ),
            errors=errors,
        )

    def _rate_period_home(self) -> dict[str, Any]:
        return self._home

    def _async_save_home(self, home: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(
            title=TITLE, data={CONF_UNIT: self._unit}, options=home
        )


# --- Home options flow ---


class ComfortOptimizerOptionsFlow(_RatePeriodStepMixin, OptionsFlow):
    """Edit the home: its settings, and its rate periods in schedule mode."""

    def __init__(self) -> None:
        """Initialize the flow."""
        # A home waiting for its first rate period (switched to schedule).
        self._pending: dict[str, Any] | None = None

    @property
    def _unit(self) -> str:
        return self.config_entry.data[CONF_UNIT]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to edit."""
        menu = ["general"]
        if _stored_home(self.config_entry)[CONF_PRICE_MODE] == PRICE_MODE_SCHEDULE:
            menu.append("rate_periods")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_general(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Every home setting except the rate periods."""
        stored = _stored_home(self.config_entry)
        current = stored
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if user_input is not None:
            home = _home_from_input(user_input, stored)
            errors = _validate_home(
                self.hass,
                self._unit,
                home,
                # Re-check the forecast only if the price source changed.
                check_price_sensor=(
                    home[CONF_PRICE_MODE] != stored[CONF_PRICE_MODE]
                    or home[CONF_PRICE_SENSOR] != stored[CONF_PRICE_SENSOR]
                ),
            )
            if "base" not in errors and (
                zone := _zone_with_invalid_overrides(
                    self.config_entry, home, self._unit
                )
            ):
                errors["base"] = "zone_overrides_invalid"
                placeholders["zone"] = zone
            if not errors:
                if (
                    home[CONF_PRICE_MODE] == PRICE_MODE_SCHEDULE
                    and not home[CONF_RATE_PERIODS]
                ):
                    # Schedule mode needs a period: add the first one now.
                    self._pending = home
                    return await self.async_step_add_rate_period()
                return self._async_save_home(home)
            current = home
        return self.async_show_form(
            step_id="general",
            data_schema=_home_schema(
                self.hass, self._unit, current, show_comfort="base" in errors
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_rate_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add or remove one rate period."""
        menu = ["add_rate_period"]
        if _stored_home(self.config_entry)[CONF_RATE_PERIODS]:
            menu.append("remove_rate_period")
        return self.async_show_menu(step_id="rate_periods", menu_options=menu)

    async def async_step_remove_rate_period(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Remove one rate period."""
        home = _stored_home(self.config_entry)
        periods = home[CONF_RATE_PERIODS]
        errors: dict[str, str] = {}
        if user_input is not None:
            if home[CONF_PRICE_MODE] == PRICE_MODE_SCHEDULE and len(periods) <= 1:
                errors["base"] = "rate_periods_required"
            else:
                index = int(user_input[REMOVE_PERIOD])
                kept = [p for i, p in enumerate(periods) if i != index]
                return self._async_save_home({**home, CONF_RATE_PERIODS: kept})
        options = [
            SelectOptionDict(value=str(i), label=_period_label(period))
            for i, period in enumerate(periods)
        ]
        schema = probatio.Schema(
            {
                probatio.Required(REMOVE_PERIOD): SelectSelector(
                    SelectSelectorConfig(
                        options=options, mode=SelectSelectorMode.LIST
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="remove_rate_period", data_schema=schema, errors=errors
        )

    def _rate_period_home(self) -> dict[str, Any]:
        if self._pending is not None:
            return self._pending
        return _stored_home(self.config_entry)

    def _async_save_home(self, home: dict[str, Any]) -> ConfigFlowResult:
        return self.async_create_entry(data=home)


# --- Zone subentry flow ---


def _zone_defaults(unit: str) -> dict[str, Any]:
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


def _zone_schema(unit: str, current: Mapping[str, Any]) -> probatio.Schema:
    advanced = probatio.Schema(
        {
            _required(CONF_WRITE_MIN_CHANGE, current[CONF_WRITE_MIN_CHANGE]): _number(
                unit=_unit_label(unit), minimum=0, step=0.1
            ),
            _required(
                CONF_WRITE_MIN_INTERVAL_MIN, current[CONF_WRITE_MIN_INTERVAL_MIN]
            ): _number(unit="min", minimum=0, step=1),
            _required(CONF_MANUAL_PAUSE_H, current[CONF_MANUAL_PAUSE_H]): _number(
                unit="h", minimum=0, step=0.5
            ),
            _required(CONF_UNOCC_DELAY_MIN, current[CONF_UNOCC_DELAY_MIN]): _number(
                unit="min", minimum=0, step=1
            ),
            _required(CONF_RECOVERY_MIN, current[CONF_RECOVERY_MIN]): _number(
                unit="min", minimum=1, step=1
            ),
            _required(CONF_STALE_MIN, current[CONF_STALE_MIN]): _number(
                unit="min", minimum=1, step=1
            ),
        }
    )
    return probatio.Schema(
        {
            _required(CONF_NAME, current.get(CONF_NAME) or None): TextSelector(),
            _required(CONF_CLIMATE, current.get(CONF_CLIMATE)): _entity(
                {"domain": "climate"}
            ),
            _optional(CONF_TEMP_SENSORS, current): _entity(
                _TEMPERATURE, multiple=True
            ),
            _required(CONF_TEMP_COMBINE, current[CONF_TEMP_COMBINE]): _select(
                TEMP_COMBINES, CONF_TEMP_COMBINE
            ),
            _optional(CONF_HUMIDITY_SENSORS, current): _entity(
                _HUMIDITY, multiple=True
            ),
            _optional(CONF_POWER_SENSOR, current): _entity(_POWER_OR_ENERGY),
            _optional(
                CONF_RATED_KW, current, visible=_not_exists(CONF_POWER_SENSOR)
            ): _number(unit="kW", minimum=0.01),
            _optional(CONF_DEHUMIDIFIER, current): _entity(
                {"domain": "humidifier", "device_class": "dehumidifier"}
            ),
            _optional(
                CONF_DEHUM_POWER_SENSOR, current, visible=_exists(CONF_DEHUMIDIFIER)
            ): _entity(_POWER_OR_ENERGY),
            _optional(
                CONF_DEHUM_RATED_W,
                current,
                visible=[
                    _exists(CONF_DEHUMIDIFIER),
                    _not_exists(CONF_DEHUM_POWER_SENSOR),
                ],
            ): _number(unit="W", minimum=1),
            _optional(CONF_FAN_CONTROL, current): _entity(
                {"domain": ["select", "fan"]}
            ),
            _optional(CONF_WINDOW_SENSORS, current): _entity(_WINDOW, multiple=True),
            _optional(CONF_OCCUPANCY_SENSORS, current): _entity(
                _OCCUPANCY, multiple=True
            ),
            _required(CONF_BEDROOM, current[CONF_BEDROOM]): BooleanSelector(),
            _required(CONF_MIN_GAP, current[CONF_MIN_GAP]): _number(
                unit=_unit_label(unit), step=0.1
            ),
            probatio.Required(SECTION_ADVANCED): section(
                advanced, {"collapsed": True}
            ),
        }
    )


def _zone_from_input(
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
        zone[key] = value if _is_set(value) else None
    for key in _ZONE_LIST_KEYS:
        zone[key] = list(user_input.get(key) or [])
    advanced = user_input[SECTION_ADVANCED]
    for key in _ZONE_ADVANCED_KEYS:
        zone[key] = advanced[key]
    zone[CONF_OVERRIDES] = dict(overrides)
    return zone


def _validate_zone(
    hass: HomeAssistant,
    unit: str,
    zone: Mapping[str, Any],
    entry: ConfigEntry,
    own_id: str | None,
) -> dict[str, str]:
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


class ZoneSubentryFlow(ConfigSubentryFlow):
    """Add or reconfigure a zone: its devices and options, then overrides."""

    def __init__(self) -> None:
        """Initialize the flow."""
        self._zone: dict[str, Any] = {}

    @property
    def _reconfiguring(self) -> bool:
        return self.source == SOURCE_RECONFIGURE

    def _unit(self) -> str:
        return self._get_entry().data[CONF_UNIT]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a zone."""
        return await self._async_step_zone("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a zone, for example to swap its devices."""
        return await self._async_step_zone("reconfigure", user_input)

    async def _async_step_zone(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        unit = self._unit()
        if self._reconfiguring:
            subentry = self._get_reconfigure_subentry()
            current: dict[str, Any] = {**_zone_defaults(unit), **subentry.data}
            own_id: str | None = subentry.subentry_id
        else:
            current = _zone_defaults(unit)
            own_id = None
        errors: dict[str, str] = {}
        if user_input is not None:
            zone = _zone_from_input(user_input, current[CONF_OVERRIDES])
            errors = _validate_zone(self.hass, unit, zone, entry, own_id)
            if not errors:
                self._zone = zone
                return await self.async_step_overrides()
            current = zone
        return self.async_show_form(
            step_id=step_id,
            data_schema=_zone_schema(unit, current),
            errors=errors,
            description_placeholders={
                "min_gap_max": (
                    f"{temp_delta(unit, MIN_GAP_LIMIT_F):g} {_unit_label(unit)}"
                )
            },
        )

    async def async_step_overrides(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Optional comfort overrides; blank means the home's value."""
        entry = self._get_entry()
        unit = self._unit()
        current = self._zone[CONF_OVERRIDES]
        errors: dict[str, str] = {}
        if user_input is not None:
            overrides = _comfort_from_input(user_input)
            try:
                home = home_settings({**entry.data, **entry.options}, unit)
                zone_settings(home, overrides)
            except ValueError:
                errors["base"] = "comfort_invalid"
            else:
                zone = {**self._zone, CONF_OVERRIDES: overrides}
                if self._reconfiguring:
                    # The home's update listener reloads it.
                    return self.async_update_and_abort(
                        entry,
                        self._get_reconfigure_subentry(),
                        title=zone[CONF_NAME],
                        data=zone,
                    )
                return self.async_create_entry(title=zone[CONF_NAME], data=zone)
            current = overrides
        return self.async_show_form(
            step_id="overrides",
            data_schema=_comfort_schema(unit, current, overrides=True),
            errors=errors,
        )

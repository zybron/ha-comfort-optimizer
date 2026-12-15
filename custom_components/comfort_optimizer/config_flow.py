"""Config flow for Comfort Optimizer.

- The home is the config entry, one per Home Assistant instance. Its config
  lives in the entry options (every home key always present), so the options
  flow edits it in place; entry.data holds only the temperature unit the
  stored values are in.
- Zones are config subentries of type "zone", added and reconfigured here.
"""

from __future__ import annotations

from collections.abc import Mapping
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
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.field_visibility import ConditionOperator, FieldCondition
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TimeSelector,
)

from .const import (
    COMFORT_FIELDS,
    COMFORT_TIME_FIELDS,
    CONF_AQI_SENSOR,
    CONF_BEDROOM,
    CONF_CLIMATE,
    CONF_COMFORT_ALERTS,
    CONF_DEFAULT_PRICE,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_FAN_CONTROL,
    CONF_FLAT_PRICE,
    CONF_HANDS_OFF,
    CONF_HOME_WINDOW_SENSORS,
    CONF_HUMIDITY_SENSORS,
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
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_UNIT,
    CONF_WEATHER,
    CONF_WINDOW_SENSORS,
    DEFAULT_NOTIFY_MODE,
    DOMAIN,
    MIN_GAP_LIMIT_F,
    NOTIFY_MODE_SCRIPT,
    NOTIFY_MODE_SERVICES,
    PRICE_MODE_FLAT,
    PRICE_MODE_SCHEDULE,
    PRICE_MODE_SENSOR,
    SUBENTRY_ZONE,
    TITLE,
)
from .core.comfort import defaults_for_unit, temp_delta
from .settings import core_unit, home_settings, time_str, zone_settings
from .validation import (
    SECTION_ADVANCED,
    SECTION_COMFORT,
    ZONE_ADVANCED_KEYS,
    comfort_from_input,
    comfort_selector,
    empty_home,
    home_from_input,
    home_selectors,
    is_set,
    number_selector,
    unit_label,
    validate_home,
    validate_zone,
    zone_defaults,
    zone_from_input,
    zone_selectors,
    zone_with_invalid_overrides,
)

# Rate period form fields that are not stored as such.
FROM_MONTH = "from_month"
FROM_DAY = "from_day"
TO_MONTH = "to_month"
TO_DAY = "to_day"
# Remove-period form field: the index of the period, as a string.
REMOVE_PERIOD = "period"

_WEEKDAYS = [str(day) for day in range(7)]  # 0 = Monday


# --- Schema building blocks ---


def _optional(
    key: str,
    current: Mapping[str, Any],
    visible: FieldCondition | list[FieldCondition] | None = None,
) -> data_entry_flow.Optional:
    """An optional field, pre-filled with its current value (if any).

    A suggested value (not a default) so that the user can clear it.
    """
    kwargs: dict[str, Any] = {}
    if is_set(value := current.get(key)):
        kwargs["description"] = {"suggested_value": value}
    return data_entry_flow.Optional(key, visible=visible, **kwargs)


def _required(key: str, default: Any = None) -> probatio.Required:
    """A required field, defaulting to `default` unless it is None."""
    if default is None:
        return probatio.Required(key)
    return probatio.Required(key, default=default)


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
        schema[marker] = comfort_selector(name, unit)
    return probatio.Schema(schema)


# --- Home ---


def _stored_home(entry: ConfigEntry) -> dict[str, Any]:
    """The home config of `entry`, with every key present."""
    home = empty_home()
    home.update(entry.options)
    return home


def _home_schema(
    hass: HomeAssistant,
    unit: str,
    current: Mapping[str, Any],
    *,
    show_comfort: bool = False,
) -> probatio.Schema:
    sel = home_selectors(hass, current)
    return probatio.Schema(
        {
            _required(CONF_WEATHER, current.get(CONF_WEATHER)): sel[CONF_WEATHER],
            _required(CONF_PRICE_MODE, current.get(CONF_PRICE_MODE)): sel[
                CONF_PRICE_MODE
            ],
            _optional(
                CONF_PRICE_SENSOR,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_SENSOR),
            ): sel[CONF_PRICE_SENSOR],
            _optional(
                CONF_DEFAULT_PRICE,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_SCHEDULE),
            ): sel[CONF_DEFAULT_PRICE],
            _optional(
                CONF_FLAT_PRICE,
                current,
                visible=_is_on(CONF_PRICE_MODE, PRICE_MODE_FLAT),
            ): sel[CONF_FLAT_PRICE],
            _optional(CONF_OUTDOOR_TEMP, current): sel[CONF_OUTDOOR_TEMP],
            _optional(CONF_OUTDOOR_HUMIDITY, current): sel[CONF_OUTDOOR_HUMIDITY],
            _optional(CONF_AQI_SENSOR, current): sel[CONF_AQI_SENSOR],
            _optional(CONF_PEOPLE, current): sel[CONF_PEOPLE],
            _required(
                CONF_NOTIFY_MODE, current.get(CONF_NOTIFY_MODE) or DEFAULT_NOTIFY_MODE
            ): sel[CONF_NOTIFY_MODE],
            _optional(
                CONF_NOTIFY_SCRIPT,
                current,
                visible=_is_on(CONF_NOTIFY_MODE, NOTIFY_MODE_SCRIPT),
            ): sel[CONF_NOTIFY_SCRIPT],
            _optional(
                CONF_NOTIFY_SERVICES,
                current,
                visible=_is_on(CONF_NOTIFY_MODE, NOTIFY_MODE_SERVICES),
            ): sel[CONF_NOTIFY_SERVICES],
            _optional(CONF_HANDS_OFF, current): sel[CONF_HANDS_OFF],
            _optional(CONF_HOME_WINDOW_SENSORS, current): sel[
                CONF_HOME_WINDOW_SENSORS
            ],
            probatio.Required(SECTION_COMFORT): section(
                _comfort_schema(unit, current), {"collapsed": not show_comfort}
            ),
        }
    )


# --- Rate periods ---

_RATE_PERIOD_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_PERIOD_NAME): TextSelector(),
        probatio.Required(CONF_PERIOD_PRICE): number_selector(minimum=0),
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
        probatio.Optional(FROM_MONTH): number_selector(minimum=1, maximum=12, step=1),
        probatio.Optional(FROM_DAY): number_selector(minimum=1, maximum=31, step=1),
        probatio.Optional(TO_MONTH): number_selector(minimum=1, maximum=12, step=1),
        probatio.Optional(TO_DAY): number_selector(minimum=1, maximum=31, step=1),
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
            home = home_from_input(user_input, {})
            errors = validate_home(self.hass, unit, home)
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
            home = home_from_input(user_input, stored)
            errors = validate_home(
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
                zone := zone_with_invalid_overrides(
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


def _zone_schema(unit: str, current: Mapping[str, Any]) -> probatio.Schema:
    sel = zone_selectors(unit)
    advanced = probatio.Schema(
        {_required(key, current[key]): sel[key] for key in ZONE_ADVANCED_KEYS}
    )
    return probatio.Schema(
        {
            _required(CONF_NAME, current.get(CONF_NAME) or None): sel[CONF_NAME],
            _required(CONF_CLIMATE, current.get(CONF_CLIMATE)): sel[CONF_CLIMATE],
            _optional(CONF_TEMP_SENSORS, current): sel[CONF_TEMP_SENSORS],
            _required(CONF_TEMP_COMBINE, current[CONF_TEMP_COMBINE]): sel[
                CONF_TEMP_COMBINE
            ],
            _optional(CONF_HUMIDITY_SENSORS, current): sel[CONF_HUMIDITY_SENSORS],
            _optional(CONF_POWER_SENSOR, current): sel[CONF_POWER_SENSOR],
            _optional(
                CONF_RATED_KW, current, visible=_not_exists(CONF_POWER_SENSOR)
            ): sel[CONF_RATED_KW],
            _optional(CONF_DEHUMIDIFIER, current): sel[CONF_DEHUMIDIFIER],
            _optional(
                CONF_DEHUM_POWER_SENSOR, current, visible=_exists(CONF_DEHUMIDIFIER)
            ): sel[CONF_DEHUM_POWER_SENSOR],
            _optional(
                CONF_DEHUM_RATED_W,
                current,
                visible=[
                    _exists(CONF_DEHUMIDIFIER),
                    _not_exists(CONF_DEHUM_POWER_SENSOR),
                ],
            ): sel[CONF_DEHUM_RATED_W],
            _optional(CONF_FAN_CONTROL, current): sel[CONF_FAN_CONTROL],
            _optional(CONF_WINDOW_SENSORS, current): sel[CONF_WINDOW_SENSORS],
            _optional(CONF_OCCUPANCY_SENSORS, current): sel[CONF_OCCUPANCY_SENSORS],
            _required(CONF_BEDROOM, current[CONF_BEDROOM]): sel[CONF_BEDROOM],
            _required(CONF_MIN_GAP, current[CONF_MIN_GAP]): sel[CONF_MIN_GAP],
            probatio.Required(SECTION_ADVANCED): section(
                advanced, {"collapsed": True}
            ),
        }
    )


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
            current: dict[str, Any] = {**zone_defaults(unit), **subentry.data}
            own_id: str | None = subentry.subentry_id
        else:
            current = zone_defaults(unit)
            own_id = None
        errors: dict[str, str] = {}
        if user_input is not None:
            zone = zone_from_input(user_input, current[CONF_OVERRIDES])
            errors = validate_zone(self.hass, unit, zone, entry, own_id)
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
                    f"{temp_delta(unit, MIN_GAP_LIMIT_F):g} {unit_label(unit)}"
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
            overrides = comfort_from_input(user_input)
            try:
                home = home_settings({**entry.data, **entry.options}, unit)
                zone_settings(home, overrides)
            except ValueError:
                errors["base"] = "comfort_invalid"
            else:
                zone = {**self._zone, CONF_OVERRIDES: overrides}
                if self._reconfiguring:
                    # The comfort alerts switch is not on the form: keep it.
                    previous = self._get_reconfigure_subentry().data
                    if CONF_COMFORT_ALERTS in previous:
                        zone[CONF_COMFORT_ALERTS] = previous[CONF_COMFORT_ALERTS]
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

"""Tests for the config flow, options flow, zone subentries and setup/unload."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentryData,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.selector import NumberSelector
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import MockConfigEntry

import custom_components.comfort_optimizer as integration
from custom_components.comfort_optimizer.config_flow import (
    ComfortOptimizerConfigFlow,
    ZoneSubentryFlow,
)
from custom_components.comfort_optimizer.const import (
    COMFORT_FIELDS,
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
    CONF_UNIT,
    CONF_UNOCC_DELAY_MIN,
    CONF_WEATHER,
    CONF_WINDOW_SENSORS,
    CONF_WRITE_MIN_CHANGE,
    CONF_WRITE_MIN_INTERVAL_MIN,
    DOMAIN,
    SUBENTRY_ZONE,
    TITLE,
)
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

PRICE_SENSOR = "sensor.test_price"
CLIMATE = "climate.test_hvac"

HOME_KEYS = {
    CONF_WEATHER,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_RATE_PERIODS,
    CONF_FLAT_PRICE,
    CONF_DEFAULT_PRICE,
    CONF_OUTDOOR_TEMP,
    CONF_OUTDOOR_HUMIDITY,
    CONF_AQI_SENSOR,
    CONF_PEOPLE,
    CONF_NOTIFY_MODE,
    CONF_NOTIFY_SCRIPT,
    CONF_NOTIFY_SERVICES,
    CONF_HANDS_OFF,
    CONF_HOME_WINDOW_SENSORS,
    *COMFORT_FIELDS,
}

# The degrees F comfort defaults, as the form takes them.
F_COMFORT = {
    "max_temp": 78,
    "min_temp_awake": 70,
    "min_temp_asleep": 67,
    "sleep_start": "23:00:00",
    "sleep_end": "06:00:00",
    "humidity_goal": 55,
    "unocc_max_temp": 82,
    "unocc_min_temp": 64,
    "unocc_humidity_goal": 60,
    "precondition_limit": 74,
    "dehum_cool_floor": 74,
    "dehum_max_overcool": 2.0,
    "quiet_start": "22:00:00",
    "quiet_end": "07:00:00",
}

PEAK_INPUT = {
    "name": "Peak",
    "price": 0.21,
    "weekdays": ["0", "1", "2", "3", "4"],
    "start": "18:00",
    "end": "21:00:00",
    "from_month": 6,
    "from_day": 1,
    "to_month": 9,
    "to_day": 30,
}
PEAK_STORED = {
    "name": "Peak",
    "price": 0.21,
    "weekdays": [0, 1, 2, 3, 4],
    "start": "18:00:00",
    "end": "21:00:00",
    "date_from": [6, 1],
    "date_to": [9, 30],
}


@pytest.fixture
def fahrenheit(hass: HomeAssistant) -> None:
    """Use degrees F (the harness default is metric)."""
    hass.config.units = US_CUSTOMARY_SYSTEM


@pytest.fixture(autouse=True)
async def test_states(hass: HomeAssistant) -> None:
    """Invented test entities (no home data)."""
    hass.states.async_set("weather.test", "sunny")
    hass.states.async_set(
        PRICE_SENSOR,
        "0.2",
        {
            "prices_today": [
                {"time": "2026-12-03T00:00:00-05:00", "price": 0.2},
                {"time": "2026-12-03T01:00:00-05:00", "price": 0.21},
            ]
        },
    )
    hass.states.async_set(
        "sensor.test_price_one_point",
        "0.2",
        {"prices_today": [{"time": "2026-12-03T00:00:00-05:00", "price": 0.2}]},
    )
    hass.states.async_set("sensor.test_price_plain", "0.2")
    hass.states.async_set(
        CLIMATE, "heat_cool", {"hvac_modes": ["off", "heat", "cool", "heat_cool"]}
    )
    hass.states.async_set(
        "climate.test_hvac_2", "cool", {"hvac_modes": ["off", "cool"]}
    )
    hass.states.async_set(
        "climate.test_fan_only", "fan_only", {"hvac_modes": ["off", "fan_only"]}
    )
    hass.states.async_set("climate.test_no_modes", "off")
    hass.states.async_set("climate.test_unavailable", "unavailable")
    hass.states.async_set("climate.test_unknown", "unknown")
    hass.states.async_set(
        "climate.test_unknown_with_modes", "unknown", {"hvac_modes": ["off", "heat"]}
    )
    hass.states.async_set(
        "climate.test_unavailable_fan_only",
        "unavailable",
        {"hvac_modes": ["off", "fan_only"]},
    )
    hass.states.async_set("sensor.test_unavailable", "unavailable")
    hass.states.async_set("script.test_notify", "off")
    hass.states.async_set("person.test_a", "home")
    hass.states.async_set("sensor.test_power", "1200", {"device_class": "power"})
    hass.states.async_set(
        "humidifier.test_dehum", "off", {"device_class": "dehumidifier"}
    )


def home_input(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        CONF_WEATHER: "weather.test",
        CONF_PRICE_MODE: "sensor",
        CONF_PRICE_SENSOR: PRICE_SENSOR,
        CONF_NOTIFY_MODE: "script",
        "comfort": {},
    }
    data.update(changes)
    return data


def zone_input(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        CONF_NAME: "Main",
        CONF_CLIMATE: CLIMATE,
        CONF_RATED_KW: 3.5,
        "advanced": {},
    }
    data.update(changes)
    return data


async def start_home_flow(hass: HomeAssistant) -> dict[str, Any]:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def submit_home(hass: HomeAssistant, **changes: Any) -> dict[str, Any]:
    result = await start_home_flow(hass)
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], home_input(**changes)
    )


async def create_home(hass: HomeAssistant, **changes: Any) -> ConfigEntry:
    result = await submit_home(hass, **changes)
    assert result["type"] is FlowResultType.CREATE_ENTRY, result
    await hass.async_block_till_done()
    return result["result"]


async def start_zone_flow(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ZONE), context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    return result


async def submit_zone(
    hass: HomeAssistant, entry: ConfigEntry, **changes: Any
) -> dict[str, Any]:
    result = await start_zone_flow(hass, entry)
    return await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input(**changes)
    )


async def add_zone(
    hass: HomeAssistant,
    entry: ConfigEntry,
    overrides: dict[str, Any] | None = None,
    **changes: Any,
) -> dict[str, Any]:
    result = await submit_zone(hass, entry, **changes)
    assert result["type"] is FlowResultType.FORM, result
    assert result["step_id"] == "overrides"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], overrides or {}
    )
    await hass.async_block_till_done()
    return result


def only_zone_id(entry: ConfigEntry) -> str:
    (zone_id,) = entry.subentries
    return zone_id


# --- Home: config flow ---


@pytest.mark.usefixtures("fahrenheit")
async def test_user_flow_creates_home(hass: HomeAssistant) -> None:
    result = await submit_home(hass)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TITLE
    entry = result["result"]
    assert entry.unique_id == DOMAIN
    assert entry.data == {CONF_UNIT: UNIT_F}
    options = dict(entry.options)
    assert set(options) == HOME_KEYS
    assert options[CONF_WEATHER] == "weather.test"
    assert options[CONF_PRICE_MODE] == "sensor"
    assert options[CONF_PRICE_SENSOR] == PRICE_SENSOR
    assert options[CONF_RATE_PERIODS] == []
    assert options[CONF_FLAT_PRICE] is None
    assert options[CONF_DEFAULT_PRICE] is None
    assert options[CONF_OUTDOOR_TEMP] is None
    assert options[CONF_PEOPLE] == []
    assert options[CONF_NOTIFY_MODE] == "script"
    assert options[CONF_NOTIFY_SCRIPT] is None
    assert options[CONF_NOTIFY_SERVICES] == []
    assert options[CONF_HANDS_OFF] == []
    assert options[CONF_HOME_WINDOW_SENSORS] == []
    # Comfort defaults for degrees F, times as "HH:MM:SS".
    assert options["max_temp"] == 78
    assert options["min_temp_awake"] == 70
    assert options["min_temp_asleep"] == 67
    assert options["dehum_max_overcool"] == 2.0
    assert options["humidity_goal"] == 55
    assert options["sleep_start"] == "23:00:00"
    assert options["sleep_end"] == "06:00:00"
    assert options["quiet_start"] == "22:00:00"
    assert options["quiet_end"] == "07:00:00"
    assert {key: options[key] for key in COMFORT_FIELDS} == F_COMFORT
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_user_flow_celsius_defaults(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    assert entry.data == {CONF_UNIT: UNIT_C}
    assert entry.options["max_temp"] == 25.6
    assert entry.options["min_temp_asleep"] == 19.4
    assert entry.options["dehum_max_overcool"] == 1.1
    assert entry.options["humidity_goal"] == 55


@pytest.mark.usefixtures("fahrenheit")
async def test_user_flow_stores_entities_and_comfort(hass: HomeAssistant) -> None:
    entry = await create_home(
        hass,
        outdoor_temp="sensor.test_outdoor_temp",
        outdoor_humidity="sensor.test_outdoor_rh",
        aqi_sensor="sensor.test_aqi",
        people=["person.test_a"],
        notify_script="script.test_notify",
        hands_off=["input_boolean.test_hands_off"],
        home_window_sensors=["binary_sensor.test_door"],
        comfort={"max_temp": 77.5, "sleep_start": "22:30", "quiet_end": "06:45:00"},
    )

    options = entry.options
    assert options[CONF_OUTDOOR_TEMP] == "sensor.test_outdoor_temp"
    assert options[CONF_OUTDOOR_HUMIDITY] == "sensor.test_outdoor_rh"
    assert options[CONF_AQI_SENSOR] == "sensor.test_aqi"
    assert options[CONF_PEOPLE] == ["person.test_a"]
    assert options[CONF_NOTIFY_SCRIPT] == "script.test_notify"
    assert options[CONF_HANDS_OFF] == ["input_boolean.test_hands_off"]
    assert options[CONF_HOME_WINDOW_SENSORS] == ["binary_sensor.test_door"]
    assert options["max_temp"] == 77.5
    assert options["sleep_start"] == "22:30:00"
    assert options["quiet_end"] == "06:45:00"


@pytest.mark.usefixtures("fahrenheit")
async def test_one_home_per_instance(hass: HomeAssistant) -> None:
    await create_home(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({CONF_WEATHER: "weather.missing"}, {CONF_WEATHER: "entity_not_found"}),
        (
            {CONF_PRICE_SENSOR: "sensor.test_price_plain"},
            {CONF_PRICE_SENSOR: "price_sensor_no_forecast"},
        ),
        (
            {CONF_PRICE_SENSOR: "sensor.test_price_one_point"},
            {CONF_PRICE_SENSOR: "price_sensor_no_forecast"},
        ),
        (
            {CONF_PRICE_SENSOR: "sensor.missing"},
            {CONF_PRICE_SENSOR: "entity_not_found"},
        ),
        ({CONF_PRICE_SENSOR: None}, {CONF_PRICE_SENSOR: "price_sensor_required"}),
        (
            {CONF_PRICE_SENSOR: "sensor.test_unavailable"},
            {CONF_PRICE_SENSOR: "entity_unavailable"},
        ),
        ({CONF_PRICE_MODE: "flat"}, {CONF_FLAT_PRICE: "flat_price_required"}),
        (
            {CONF_PRICE_MODE: "schedule"},
            {CONF_DEFAULT_PRICE: "default_price_required"},
        ),
        (
            {CONF_PEOPLE: ["person.test_a"]},
            {CONF_NOTIFY_SCRIPT: "notify_script_required"},
        ),
        (
            {CONF_PEOPLE: ["person.test_a"], CONF_NOTIFY_MODE: "services"},
            {CONF_NOTIFY_SERVICES: "notify_services_required"},
        ),
        ({"comfort": {"min_temp_awake": 80}}, {"base": "comfort_invalid"}),
        ({"comfort": {"unocc_min_temp": 90}}, {"base": "comfort_invalid"}),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant, changes: dict[str, Any], errors: dict[str, str]
) -> None:
    data = home_input(**changes)
    if data.get(CONF_PRICE_SENSOR) is None:
        data.pop(CONF_PRICE_SENSOR)
    result = await start_home_flow(hass)

    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == errors

    # The form keeps working: a valid submission then creates the home. (The
    # form now defaults to what was typed, so the comfort values are resent.)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], home_input(comfort=F_COMFORT)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("fahrenheit")
async def test_notify_method_needed_only_with_people(hass: HomeAssistant) -> None:
    entry = await create_home(hass, notify_mode="services")

    assert entry.options[CONF_PEOPLE] == []
    assert entry.options[CONF_NOTIFY_SERVICES] == []


@pytest.mark.usefixtures("fahrenheit")
async def test_notify_services(hass: HomeAssistant) -> None:
    hass.services.async_register("notify", "test_phone", lambda call: None)

    entry = await create_home(
        hass,
        people=["person.test_a"],
        notify_mode="services",
        notify_services=["notify.test_phone"],
    )

    assert entry.options[CONF_NOTIFY_MODE] == "services"
    assert entry.options[CONF_NOTIFY_SERVICES] == ["notify.test_phone"]


@pytest.mark.usefixtures("fahrenheit")
async def test_flat_price_mode(hass: HomeAssistant) -> None:
    # The price sensor field is hidden in flat mode, so it is not stored.
    entry = await create_home(hass, price_mode="flat", flat_price=0.15)

    assert entry.options[CONF_PRICE_MODE] == "flat"
    assert entry.options[CONF_FLAT_PRICE] == 0.15
    assert entry.options[CONF_PRICE_SENSOR] is None


@pytest.mark.usefixtures("fahrenheit")
async def test_schedule_mode_adds_first_rate_period(hass: HomeAssistant) -> None:
    result = await submit_home(hass, price_mode="schedule", default_price=0.175)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "add_rate_period"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], PEAK_INPUT
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = result["result"].options
    assert options[CONF_PRICE_MODE] == "schedule"
    assert options[CONF_DEFAULT_PRICE] == 0.175
    assert options[CONF_PRICE_SENSOR] is None
    assert options[CONF_RATE_PERIODS] == [PEAK_STORED]


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"name": "  "}, {"name": "name_required"}),
        ({"weekdays": []}, {"weekdays": "weekdays_required"}),
        ({"start": "21:00"}, {"base": "period_empty"}),
        ({"to_day": None}, {"base": "date_invalid"}),
        ({"from_month": None}, {"base": "date_invalid"}),
        ({"from_month": 2, "from_day": 30}, {"base": "date_invalid"}),
        ({"to_month": 4, "to_day": 31}, {"base": "date_invalid"}),
        ({"from_day": 1.5}, {"base": "date_invalid"}),
    ],
)
async def test_rate_period_errors(
    hass: HomeAssistant, changes: dict[str, Any], errors: dict[str, str]
) -> None:
    result = await submit_home(hass, price_mode="schedule", default_price=0.175)
    period = {**PEAK_INPUT, **changes}
    period = {key: value for key, value in period.items() if value is not None}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], period)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "add_rate_period"
    assert result["errors"] == errors


@pytest.mark.usefixtures("fahrenheit")
async def test_rate_period_without_dates(hass: HomeAssistant) -> None:
    result = await submit_home(hass, price_mode="schedule", default_price=0.175)
    period = {
        key: value
        for key, value in PEAK_INPUT.items()
        if key not in ("from_month", "from_day", "to_month", "to_day")
    }
    period["from_month"] = 2
    period["from_day"] = 29

    result = await hass.config_entries.flow.async_configure(result["flow_id"], period)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    (stored,) = result["result"].options[CONF_RATE_PERIODS]
    assert stored["date_from"] == [2, 29]
    assert stored["date_to"] is None


# --- Home: options flow ---


async def start_options(
    hass: HomeAssistant, entry: ConfigEntry, step: str
) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


@pytest.mark.usefixtures("fahrenheit")
async def test_options_menu(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    assert result["menu_options"] == ["general"]


@pytest.mark.usefixtures("fahrenheit")
async def test_options_general_updates_and_reloads(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    result = await start_options(hass, entry, "general")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "general"

    with patch.object(
        integration, "async_setup_entry", wraps=integration.async_setup_entry
    ) as setup:
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            home_input(price_mode="flat", flat_price=0.15, comfort={"max_temp": 77}),
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup.call_count == 1
    assert entry.state is ConfigEntryState.LOADED
    assert set(entry.options) == HOME_KEYS
    assert entry.options[CONF_PRICE_MODE] == "flat"
    assert entry.options[CONF_FLAT_PRICE] == 0.15
    assert entry.options[CONF_PRICE_SENSOR] is None
    assert entry.options["max_temp"] == 77
    assert entry.data == {CONF_UNIT: UNIT_F}


@pytest.mark.usefixtures("fahrenheit")
async def test_options_general_errors(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        home_input(price_mode="flat", comfort={"min_temp_asleep": 79}),
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "general"
    assert result["errors"] == {
        CONF_FLAT_PRICE: "flat_price_required",
        "base": "comfort_invalid",
    }


async def test_options_general_keeps_unit_of_entry(hass: HomeAssistant) -> None:
    entry = await create_home(hass)  # in degrees C
    hass.config.units = US_CUSTOMARY_SYSTEM
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(comfort={})
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The stored values (degrees C) are kept, not replaced by F defaults.
    assert entry.data == {CONF_UNIT: UNIT_C}
    assert entry.options["max_temp"] == 25.6


@pytest.mark.usefixtures("fahrenheit")
async def test_options_switch_to_schedule_needs_a_period(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(price_mode="schedule", default_price=0.175)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "add_rate_period"
    # Nothing is saved until the first period is added.
    assert entry.options[CONF_PRICE_MODE] == "sensor"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], PEAK_INPUT
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PRICE_MODE] == "schedule"
    assert entry.options[CONF_RATE_PERIODS] == [PEAK_STORED]


async def create_schedule_home(hass: HomeAssistant) -> ConfigEntry:
    result = await submit_home(hass, price_mode="schedule", default_price=0.175)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], PEAK_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


@pytest.mark.usefixtures("fahrenheit")
async def test_options_rate_periods_add_and_remove(hass: HomeAssistant) -> None:
    entry = await create_schedule_home(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["menu_options"] == ["general", "rate_periods"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "rate_periods"}
    )
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["add_rate_period", "remove_rate_period"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_rate_period"}
    )
    assert result["step_id"] == "add_rate_period"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Weekend",
            "price": 0.12,
            "weekdays": ["5", "6"],
            "start": "08:00",
            "end": "20:00",
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    weekend = {
        "name": "Weekend",
        "price": 0.12,
        "weekdays": [5, 6],
        "start": "08:00:00",
        "end": "20:00:00",
        "date_from": None,
        "date_to": None,
    }
    assert entry.options[CONF_RATE_PERIODS] == [PEAK_STORED, weekend]

    # Remove the first one.
    result = await start_options(hass, entry, "rate_periods")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "remove_rate_period"}
    )
    assert result["step_id"] == "remove_rate_period"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"period": "0"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_RATE_PERIODS] == [weekend]

    # The last one cannot be removed while the mode is schedule.
    result = await start_options(hass, entry, "rate_periods")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "remove_rate_period"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"period": "0"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "rate_periods_required"}
    assert entry.options[CONF_RATE_PERIODS] == [weekend]


@pytest.mark.usefixtures("fahrenheit")
async def test_options_general_keeps_rate_periods(hass: HomeAssistant) -> None:
    entry = await create_schedule_home(hass)
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(price_mode="flat", flat_price=0.15)
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_RATE_PERIODS] == [PEAK_STORED]


@pytest.mark.usefixtures("fahrenheit")
async def test_options_general_clears_fields(hass: HomeAssistant) -> None:
    entry = await create_home(
        hass,
        outdoor_temp="sensor.test_outdoor_temp",
        people=["person.test_a"],
        notify_script="script.test_notify",
    )
    result = await start_options(hass, entry, "general")

    # The cleared fields are simply not submitted.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input()
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_OUTDOOR_TEMP] is None
    assert entry.options[CONF_PEOPLE] == []
    assert entry.options[CONF_NOTIFY_SCRIPT] is None


@pytest.mark.usefixtures("fahrenheit")
async def test_options_unchanged_price_sensor_skips_forecast_check(
    hass: HomeAssistant,
) -> None:
    entry = await create_home(hass)
    # The forecast is briefly gone, or the sensor is unavailable.
    hass.states.async_set(PRICE_SENSOR, "unavailable")
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(comfort={"max_temp": 77})
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["max_temp"] == 77
    assert entry.options[CONF_PRICE_SENSOR] == PRICE_SENSOR


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    "home",
    [
        {},  # the sensor changes
        {CONF_PRICE_MODE: "flat", CONF_FLAT_PRICE: 0.15},  # the mode changes
    ],
)
async def test_options_changed_price_source_checks_forecast(
    hass: HomeAssistant, home: dict[str, Any]
) -> None:
    entry = await create_home(hass, **home)
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(price_sensor="sensor.test_price_plain")
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_PRICE_SENSOR: "price_sensor_no_forecast"}


@pytest.mark.usefixtures("fahrenheit")
async def test_options_home_change_checks_zone_overrides(hass: HomeAssistant) -> None:
    entry = await create_home(hass, comfort={"max_temp": 80})
    await add_zone(hass, entry, name="Bedroom", overrides={"min_temp_awake": 79})
    result = await start_options(hass, entry, "general")

    # A home max of 78 is below the zone's awake minimum of 79.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(comfort={**F_COMFORT, "max_temp": 78})
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "general"
    assert result["errors"] == {"base": "zone_overrides_invalid"}
    assert result["description_placeholders"] == {"zone": "Bedroom"}
    assert entry.options["max_temp"] == 80

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input(comfort={**F_COMFORT, "max_temp": 79})
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["max_temp"] == 79


# --- Zones: subentry flow ---


def test_supported_subentry_types() -> None:
    entry = MockConfigEntry(domain=DOMAIN)
    assert ComfortOptimizerConfigFlow.async_get_supported_subentry_types(entry) == {
        SUBENTRY_ZONE: ZoneSubentryFlow
    }


@pytest.mark.usefixtures("fahrenheit")
async def test_add_zone_defaults(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await add_zone(hass, entry)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Main"
    subentry = entry.subentries[only_zone_id(entry)]
    assert subentry.subentry_type == SUBENTRY_ZONE
    assert subentry.title == "Main"
    assert dict(subentry.data) == {
        CONF_NAME: "Main",
        CONF_CLIMATE: CLIMATE,
        CONF_TEMP_SENSORS: [],
        CONF_TEMP_COMBINE: "mean",
        CONF_HUMIDITY_SENSORS: [],
        CONF_POWER_SENSOR: None,
        CONF_RATED_KW: 3.5,
        CONF_DEHUMIDIFIER: None,
        CONF_DEHUM_POWER_SENSOR: None,
        CONF_DEHUM_RATED_W: None,
        CONF_FAN_CONTROL: None,
        CONF_WINDOW_SENSORS: [],
        CONF_OCCUPANCY_SENSORS: [],
        CONF_BEDROOM: False,
        CONF_MIN_GAP: 2.0,
        CONF_WRITE_MIN_CHANGE: 1.0,
        CONF_WRITE_MIN_INTERVAL_MIN: 30,
        CONF_MANUAL_PAUSE_H: 3,
        CONF_UNOCC_DELAY_MIN: 30,
        CONF_RECOVERY_MIN: 20,
        CONF_STALE_MIN: 60,
        CONF_OVERRIDES: {},
    }


async def test_add_zone_celsius_defaults(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await add_zone(hass, entry)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = entry.subentries[only_zone_id(entry)].data
    assert data[CONF_MIN_GAP] == 1.1
    assert data[CONF_WRITE_MIN_CHANGE] == 0.6


@pytest.mark.usefixtures("fahrenheit")
async def test_add_zone_all_roles(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await add_zone(
        hass,
        entry,
        name="  Upstairs  ",
        temp_sensors=["sensor.test_t1", "sensor.test_t2"],
        temp_combine="max",
        humidity_sensors=["sensor.test_rh"],
        power_sensor="sensor.test_power",
        dehumidifier="humidifier.test_dehum",
        dehum_power_sensor="sensor.test_dehum_power",
        fan_control="select.test_fan",
        window_sensors=["binary_sensor.test_window"],
        occupancy_sensors=["binary_sensor.test_motion"],
        bedroom=True,
        min_gap=3,
        advanced={
            CONF_WRITE_MIN_CHANGE: 0.5,
            CONF_WRITE_MIN_INTERVAL_MIN: 15,
            CONF_MANUAL_PAUSE_H: 2,
            CONF_UNOCC_DELAY_MIN: 45,
            CONF_RECOVERY_MIN: 25,
            CONF_STALE_MIN: 90,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Upstairs"
    data = entry.subentries[only_zone_id(entry)].data
    assert data[CONF_NAME] == "Upstairs"
    assert data[CONF_TEMP_SENSORS] == ["sensor.test_t1", "sensor.test_t2"]
    assert data[CONF_TEMP_COMBINE] == "max"
    assert data[CONF_HUMIDITY_SENSORS] == ["sensor.test_rh"]
    assert data[CONF_POWER_SENSOR] == "sensor.test_power"
    # rated_kw is hidden (and so not stored) when a power sensor is set.
    assert data[CONF_RATED_KW] is None
    assert data[CONF_DEHUMIDIFIER] == "humidifier.test_dehum"
    assert data[CONF_DEHUM_POWER_SENSOR] == "sensor.test_dehum_power"
    assert data[CONF_DEHUM_RATED_W] is None
    assert data[CONF_FAN_CONTROL] == "select.test_fan"
    assert data[CONF_WINDOW_SENSORS] == ["binary_sensor.test_window"]
    assert data[CONF_OCCUPANCY_SENSORS] == ["binary_sensor.test_motion"]
    assert data[CONF_BEDROOM] is True
    assert data[CONF_MIN_GAP] == 3
    assert data[CONF_WRITE_MIN_CHANGE] == 0.5
    assert data[CONF_WRITE_MIN_INTERVAL_MIN] == 15
    assert data[CONF_MANUAL_PAUSE_H] == 2
    assert data[CONF_UNOCC_DELAY_MIN] == 45
    assert data[CONF_RECOVERY_MIN] == 25
    assert data[CONF_STALE_MIN] == 90


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    "climate", [CLIMATE, "climate.test_hvac_2", "climate.test_unknown_with_modes"]
)
async def test_zone_climate_accepted(hass: HomeAssistant, climate: str) -> None:
    entry = await create_home(hass)

    result = await submit_zone(hass, entry, climate=climate)

    assert result["step_id"] == "overrides"


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize("modes", [["heat"], ["cool"], ["heat_cool"]])
async def test_zone_climate_any_heat_or_cool_mode(
    hass: HomeAssistant, modes: list[str]
) -> None:
    hass.states.async_set("climate.test_one_mode", "off", {"hvac_modes": modes})
    entry = await create_home(hass)

    result = await submit_zone(hass, entry, climate="climate.test_one_mode")

    assert result["step_id"] == "overrides"


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        (
            {CONF_CLIMATE: "climate.test_fan_only"},
            {CONF_CLIMATE: "climate_no_heat_cool"},
        ),
        (
            {CONF_CLIMATE: "climate.test_no_modes"},
            {CONF_CLIMATE: "climate_no_heat_cool"},
        ),
        ({CONF_CLIMATE: "climate.missing"}, {CONF_CLIMATE: "entity_not_found"}),
        (
            {CONF_CLIMATE: "climate.test_unavailable"},
            {CONF_CLIMATE: "entity_unavailable"},
        ),
        (
            {CONF_CLIMATE: "climate.test_unknown"},
            {CONF_CLIMATE: "entity_unavailable"},
        ),
        (
            {CONF_CLIMATE: "climate.test_unavailable_fan_only"},
            {CONF_CLIMATE: "climate_no_heat_cool"},
        ),
        ({CONF_RATED_KW: None}, {CONF_RATED_KW: "rated_kw_required"}),
        (
            {CONF_DEHUMIDIFIER: "humidifier.test_dehum"},
            {CONF_DEHUM_RATED_W: "dehum_rated_w_required"},
        ),
        ({CONF_MIN_GAP: -0.5}, {CONF_MIN_GAP: "min_gap_invalid"}),
        ({CONF_MIN_GAP: 10}, {CONF_MIN_GAP: "min_gap_invalid"}),
        ({CONF_MIN_GAP: 12}, {CONF_MIN_GAP: "min_gap_invalid"}),
        ({CONF_NAME: "   "}, {CONF_NAME: "name_required"}),
    ],
)
async def test_zone_errors(
    hass: HomeAssistant, changes: dict[str, Any], errors: dict[str, str]
) -> None:
    entry = await create_home(hass)
    data = zone_input(**changes)
    data = {key: value for key, value in data.items() if value is not None}
    result = await start_zone_flow(hass, entry)

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], data
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == errors

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input(min_gap=2.0)
    )
    assert result["step_id"] == "overrides"


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize("min_gap", [0, 9.9])
async def test_zone_min_gap_bounds_fahrenheit(
    hass: HomeAssistant, min_gap: float
) -> None:
    entry = await create_home(hass)

    result = await submit_zone(hass, entry, min_gap=min_gap)

    assert result["step_id"] == "overrides"


@pytest.mark.parametrize(("min_gap", "ok"), [(5.5, True), (5.6, False)])
async def test_zone_min_gap_bounds_celsius(
    hass: HomeAssistant, min_gap: float, ok: bool
) -> None:
    entry = await create_home(hass)

    result = await submit_zone(hass, entry, min_gap=min_gap)

    if ok:
        assert result["step_id"] == "overrides"
    else:
        assert result["errors"] == {CONF_MIN_GAP: "min_gap_invalid"}


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_dehumidifier_with_rated_w(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await add_zone(
        hass, entry, dehumidifier="humidifier.test_dehum", dehum_rated_w=300
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.subentries[only_zone_id(entry)].data[CONF_DEHUM_RATED_W] == 300


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_name_taken(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    await add_zone(hass, entry, name="Main")

    result = await submit_zone(hass, entry, name=" mAIN ")

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_NAME: "name_taken"}


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_overrides_stored_only_when_set(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    result = await add_zone(
        hass, entry, overrides={"max_temp": 76, "sleep_start": "22:00"}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = entry.subentries[only_zone_id(entry)].data
    assert data[CONF_OVERRIDES] == {"max_temp": 76, "sleep_start": "22:00:00"}


@pytest.mark.usefixtures("fahrenheit")
@pytest.mark.parametrize(
    "overrides",
    [
        {"min_temp_awake": 79},  # above the home's max of 78
        {"max_temp": 66},  # below the home's asleep min of 67
        {"humidity_goal": 101},
    ],
)
async def test_zone_overrides_invalid(
    hass: HomeAssistant, overrides: dict[str, Any]
) -> None:
    entry = await create_home(hass)
    result = await submit_zone(hass, entry)

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], overrides
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "overrides"
    assert result["errors"] == {"base": "comfort_invalid"}


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_overrides_checked_against_home_settings(
    hass: HomeAssistant,
) -> None:
    # With a home max of 80, a zone awake minimum of 79 is fine.
    entry = await create_home(hass, comfort={"max_temp": 80})

    result = await add_zone(hass, entry, overrides={"min_temp_awake": 79})

    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_reconfigure(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    await add_zone(hass, entry, overrides={"max_temp": 76})
    zone_id = only_zone_id(entry)
    await add_zone(hass, entry, name="Other")

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ZONE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": zone_id},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    # Another zone's name is taken; its own name is not.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input(name="other")
    )
    assert result["errors"] == {CONF_NAME: "name_taken"}
    with patch.object(
        integration, "async_setup_entry", wraps=integration.async_setup_entry
    ) as setup:
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"],
            zone_input(name="main", climate="climate.test_hvac_2", rated_kw=2.5),
        )
        assert result["step_id"] == "overrides"
        # A blank overrides form clears the zone's overrides.
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], {}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert setup.call_count == 1
    subentry = entry.subentries[zone_id]
    assert subentry.title == "main"
    assert subentry.data[CONF_NAME] == "main"
    assert subentry.data[CONF_CLIMATE] == "climate.test_hvac_2"
    assert subentry.data[CONF_RATED_KW] == 2.5
    assert subentry.data[CONF_OVERRIDES] == {}
    assert len(entry.subentries) == 2


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_reconfigure_clears_power_sensor(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    await add_zone(hass, entry, power_sensor="sensor.test_power")
    zone_id = only_zone_id(entry)
    assert entry.subentries[zone_id].data[CONF_POWER_SENSOR] == "sensor.test_power"
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ZONE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": zone_id},
    )

    # Without the power sensor the rated power is needed.
    data = zone_input()
    data.pop(CONF_RATED_KW)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], data
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_RATED_KW: "rated_kw_required"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input(rated_kw=2.0)
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    data = entry.subentries[zone_id].data
    assert data[CONF_POWER_SENSOR] is None
    assert data[CONF_RATED_KW] == 2.0


def number_units(schema: Any) -> list[str]:
    """The unit_of_measurement of every number selector in a form schema."""
    units = []
    for value in schema.schema.values():
        if isinstance(value, section):
            units.extend(number_units(value.schema))
        elif isinstance(value, NumberSelector):
            units.append(value.config.get("unit_of_measurement", ""))
    return units


@pytest.mark.parametrize(("units", "expected"), [("F", "10 F"), ("C", "5.6 C")])
async def test_zone_form_text_is_ascii(
    hass: HomeAssistant, units: str, expected: str
) -> None:
    if units == "F":
        hass.config.units = US_CUSTOMARY_SYSTEM
    entry = await create_home(hass)

    result = await start_zone_flow(hass, entry)

    assert result["description_placeholders"] == {"min_gap_max": expected}
    zone_units = number_units(result["data_schema"])
    assert units in zone_units
    assert all(unit.isascii() for unit in zone_units)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input()
    )
    assert result["step_id"] == "overrides"
    override_units = number_units(result["data_schema"])
    assert units in override_units
    assert all(unit.isascii() for unit in override_units)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "general"}
    )
    home_units = number_units(result["data_schema"])
    assert units in home_units
    assert all(unit.isascii() for unit in home_units)


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_add_and_remove_reload_the_home(hass: HomeAssistant) -> None:
    entry = await create_home(hass)

    with patch.object(
        integration, "async_setup_entry", wraps=integration.async_setup_entry
    ) as setup:
        await add_zone(hass, entry)
        assert setup.call_count == 1
        assert hass.config_entries.async_remove_subentry(entry, only_zone_id(entry))
        await hass.async_block_till_done()
        assert setup.call_count == 2

    assert entry.state is ConfigEntryState.LOADED
    assert entry.subentries == {}


@pytest.mark.usefixtures("fahrenheit")
async def test_removing_zone_removes_its_entities(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    await add_zone(hass, entry)
    zone_id = only_zone_id(entry)
    registry = er.async_get(hass)

    def zone_entities() -> list[er.RegistryEntry]:
        return [
            e
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            if e.config_subentry_id == zone_id
        ]

    assert zone_entities()
    assert hass.config_entries.async_remove_subentry(entry, zone_id)
    await hass.async_block_till_done()
    assert zone_entities() == []


# --- Setup and unload ---


async def test_setup_and_unload(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        data={CONF_UNIT: UNIT_C},
        options={CONF_WEATHER: "weather.test"},
        subentries_data=[
            ConfigSubentryData(
                # Every zone has a climate entity (the zone flow requires one).
                data={CONF_NAME: "Main", CONF_CLIMATE: CLIMATE},
                subentry_type=SUBENTRY_ZONE,
                title="Main",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert entry.update_listeners == []


@pytest.mark.usefixtures("fahrenheit")
async def test_options_general_keeps_window_suggestions_off(
    hass: HomeAssistant,
) -> None:
    entry = await create_home(hass)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "window_suggestions": False}
    )
    result = await start_options(hass, entry, "general")

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], home_input()
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["window_suggestions"] is False


@pytest.mark.usefixtures("fahrenheit")
async def test_zone_reconfigure_keeps_comfort_alerts_off(hass: HomeAssistant) -> None:
    entry = await create_home(hass)
    await add_zone(hass, entry)
    zone_id = only_zone_id(entry)
    subentry = entry.subentries[zone_id]
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, "comfort_alerts": False}
    )
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ZONE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": zone_id},
    )

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], zone_input()
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert entry.subentries[zone_id].data["comfort_alerts"] is False

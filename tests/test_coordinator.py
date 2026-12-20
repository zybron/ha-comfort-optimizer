"""Tests for the zone runtime and the home coordinator (zone.py, coordinator.py)."""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_LOGBOOK_ENTRY
from homeassistant.core import (
    Context,
    CoreState,
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.comfort_optimizer import coordinator as coordinator_module
from custom_components.comfort_optimizer import inputs as inputs_module
from custom_components.comfort_optimizer import zone as zone_module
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
)
from custom_components.comfort_optimizer.coordinator import HomeCoordinator
from custom_components.comfort_optimizer.core.types import Sample, ThermalParams
from custom_components.comfort_optimizer.core.validation import UNIT_F
from custom_components.comfort_optimizer.store import _encode_thermal
from custom_components.comfort_optimizer.zone import (
    STATUS_PRIORITY,
    ZoneRuntime,
    ZoneStatus,
    pick_status,
)

TZ = ZoneInfo("America/New_York")
AFTERNOON = datetime(2026, 7, 15, 16, 0, tzinfo=TZ)

CLIMATE = "climate.test_main"
CLIMATE_2 = "climate.test_upstairs"
TEMP = "sensor.test_main_temperature"
TEMP_2 = "sensor.test_main_temperature_2"
HUMIDITY = "sensor.test_main_humidity"
WEATHER = "weather.test"
PRICE = "sensor.test_price"
HANDS_OFF = "input_boolean.test_hands_off"
MOTION = "binary_sensor.test_main_motion"
WINDOW = "binary_sensor.test_window"
DEHUM = "humidifier.test_dehumidifier"
FAN = "select.test_fan_speed"
PRICE_ISSUE = "price_source_unavailable"

RANGE = (
    ClimateEntityFeature.TARGET_TEMPERATURE
    | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
    | ClimateEntityFeature.FAN_MODE
)
PARAMS = ThermalParams(
    a=0.02,
    g=0.05,
    c_cool=-1.0,
    c_heat=1.0,
    max_cool_kwh=0.75,
    max_heat_kwh=0.75,
    rmse=0.3,
    n_samples=1000,
    low_confidence=False,
    fitted_at=datetime(2026, 7, 1, tzinfo=UTC),
)
PEAK = {
    "name": "Peak",
    "price": 0.40,
    "weekdays": [0, 1, 2, 3, 4, 5, 6],
    "start": "18:00:00",
    "end": "21:00:00",
    "date_from": None,
    "date_to": None,
}
# The surrogate (no model) band in the default 70-78 F awake limits.
SAFE = (71.5, 76.5)


# --- the fake home ---


class World:
    """Fake climates, a dehumidifier and a weather entity that record every call."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.forecast_fails = False
        self.forecast_hangs = False
        self.forecast_start: datetime | None = None
        # Climates that take calls without showing them (a slow cloud thermostat).
        self.lagging: set[str] = set()
        for service in ("set_temperature", "set_hvac_mode", "set_fan_mode"):
            hass.services.async_register("climate", service, self._climate)
        for service in ("turn_on", "turn_off", "set_humidity"):
            hass.services.async_register("humidifier", service, self._humidifier)
        hass.services.async_register("select", "select_option", self._select)
        hass.services.async_register(
            "weather", "get_forecasts", self._forecast, supports_response=SupportsResponse.ONLY
        )
        self.climate(CLIMATE)
        self.weather()

    def climate(self, entity_id: str = CLIMATE, state: str = "heat_cool", **attrs: Any) -> None:
        base: dict[str, Any] = {
            "hvac_modes": ["off", "heat", "cool", "heat_cool"],
            "min_temp": 50,
            "max_temp": 90,
            "target_temp_step": 0.5,
            "supported_features": RANGE,
            "target_temp_low": 68,
            "target_temp_high": 79,
            "current_temperature": 76,
            "fan_modes": ["auto", "on"],
            "fan_mode": "auto",
            "hvac_action": "idle",
        }
        current = self.hass.states.get(entity_id)
        if current is not None:
            base = dict(current.attributes)
        self.hass.states.async_set(entity_id, state, {**base, **attrs}, context=Context())

    def weather(self, temp: float = 95, **attrs: Any) -> None:
        self.hass.states.async_set(
            WEATHER,
            "sunny",
            {
                "temperature": temp,
                "temperature_unit": UNIT_F,
                "humidity": 40,
                "dew_point": 66,
                **attrs,
            },
        )

    async def _climate(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        data = {k: v for k, v in call.data.items() if k != "entity_id"}
        self.calls.append((f"climate.{call.service}", entity_id, data))
        if entity_id in self.lagging:
            return
        current = self.hass.states.get(entity_id)
        assert current is not None
        attrs = dict(current.attributes)
        state = data.get("hvac_mode", current.state)
        for key in ("temperature", "target_temp_low", "target_temp_high", "fan_mode"):
            if key in data:
                attrs[key] = data[key]
        self.hass.states.async_set(entity_id, state, attrs, context=call.context)

    async def _select(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        self.calls.append(("select.select_option", entity_id, {"option": call.data["option"]}))
        current = self.hass.states.get(entity_id)
        assert current is not None
        self.hass.states.async_set(
            entity_id, call.data["option"], current.attributes, context=call.context
        )

    async def _humidifier(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        data = {k: v for k, v in call.data.items() if k != "entity_id"}
        self.calls.append((f"humidifier.{call.service}", entity_id, data))
        current = self.hass.states.get(entity_id)
        assert current is not None
        attrs = dict(current.attributes)
        state = current.state
        if call.service == "turn_on":
            state = "on"
        elif call.service == "turn_off":
            state = "off"
        else:
            attrs["humidity"] = data["humidity"]
        self.hass.states.async_set(entity_id, state, attrs, context=call.context)

    async def _forecast(self, call: ServiceCall) -> ServiceResponse:
        if self.forecast_fails:
            raise HomeAssistantError("test forecast failure")
        if self.forecast_hangs:
            await asyncio.Event().wait()
        start = self.forecast_start or dt_util.now().replace(minute=0, second=0, microsecond=0)
        items = [
            {
                "datetime": (start + timedelta(hours=h)).isoformat(),
                "temperature": 95,
                "humidity": 40,
                "dew_point": 66,
                "precipitation_probability": 0,
                "precipitation": 0,
            }
            for h in range(40)
        ]
        return {WEATHER: {"forecast": items}}

    def climate_calls(self, entity_id: str = CLIMATE) -> list[tuple[str, dict[str, Any]]]:
        return [
            (service, data)
            for service, eid, data in self.calls
            if eid == entity_id and service.startswith("climate.")
        ]

    def device_calls(self, entity_id: str) -> list[str]:
        return [service for service, eid, _ in self.calls if eid == entity_id]


def home_options(**changes: Any) -> dict[str, Any]:
    options: dict[str, Any] = dict.fromkeys(COMFORT_FIELDS)
    options.update(
        {
            CONF_WEATHER: WEATHER,
            CONF_PRICE_MODE: "flat",
            CONF_PRICE_SENSOR: None,
            CONF_RATE_PERIODS: [],
            CONF_FLAT_PRICE: 0.15,
            CONF_DEFAULT_PRICE: None,
            CONF_OUTDOOR_TEMP: None,
            CONF_OUTDOOR_HUMIDITY: None,
            CONF_AQI_SENSOR: None,
            CONF_PEOPLE: [],
            CONF_NOTIFY_MODE: "script",
            CONF_NOTIFY_SCRIPT: None,
            CONF_NOTIFY_SERVICES: [],
            CONF_HANDS_OFF: [HANDS_OFF],
            CONF_HOME_WINDOW_SENSORS: [],
        }
    )
    options.update(changes)
    return options


def zone_data(name: str = "Main", climate: str = CLIMATE, **changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        CONF_NAME: name,
        CONF_CLIMATE: climate,
        CONF_TEMP_SENSORS: [],
        CONF_TEMP_COMBINE: "mean",
        CONF_HUMIDITY_SENSORS: [],
        CONF_POWER_SENSOR: None,
        CONF_RATED_KW: 3.0,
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
    data.update(changes)
    return data


def make_entry(
    hass: HomeAssistant, zones: list[dict[str, Any]], unique_id: str = DOMAIN, **options: Any
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=unique_id,
        data={CONF_UNIT: UNIT_F},
        options=home_options(**options),
        subentries_data=[
            ConfigSubentryData(
                data=z, subentry_type=SUBENTRY_ZONE, title=z[CONF_NAME], unique_id=None
            )
            for z in zones
        ],
    )
    entry.add_to_hass(hass)
    return entry


def store_zone(
    hass_storage: dict[str, Any],
    entry: MockConfigEntry,
    name: str,
    *,
    params: ThermalParams | None = None,
    **state: Any,
) -> None:
    """Stored models and runtime state for a zone, before setup."""
    zone_id = next(sid for sid, sub in entry.subentries.items() if sub.title == name)
    key = f"{DOMAIN}.{entry.entry_id}.{zone_id}"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {
            "thermal": None if params is None else _encode_thermal(params),
            "humidity": None,
            "state": state,
        },
    }


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> HomeCoordinator:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


def zone_named(coordinator: HomeCoordinator, name: str = "Main") -> ZoneRuntime:
    return next(z for z in coordinator.zones.values() if z.name == name)


async def run_cycle(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    coordinator: HomeCoordinator,
    minutes: float = 15,
) -> None:
    freezer.tick(timedelta(minutes=minutes))
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def settle_debouncer(hass: HomeAssistant) -> None:
    """Let a pending refresh cooldown run out, so the next request is immediate."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()


def errors_from(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelno >= logging.ERROR and r.name.startswith("custom_components.comfort_optimizer")
    ]


@pytest.fixture(autouse=True)
async def home_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("America/New_York")
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(AFTERNOON)


@pytest.fixture
def world(hass: HomeAssistant) -> World:
    hass.states.async_set(HANDS_OFF, "off")
    return World(hass)


# --- status ---


def test_status_priority() -> None:
    assert [s.value for s in STATUS_PRIORITY] == [
        "hands_off",
        "error",
        "stale_data",
        "windows_open",
        "paused_manual",
        "learning",
        "shadow",
        "active",
    ]
    assert pick_status([]) is ZoneStatus.ACTIVE
    assert pick_status([ZoneStatus.SHADOW, ZoneStatus.ACTIVE]) is ZoneStatus.SHADOW
    assert pick_status([ZoneStatus.SHADOW, ZoneStatus.LEARNING]) is ZoneStatus.LEARNING
    assert (
        pick_status([ZoneStatus.PAUSED_MANUAL, ZoneStatus.WINDOWS_OPEN])
        is ZoneStatus.WINDOWS_OPEN
    )
    assert pick_status([ZoneStatus.ERROR, ZoneStatus.HANDS_OFF]) is ZoneStatus.HANDS_OFF
    assert pick_status([ZoneStatus.STALE_DATA, ZoneStatus.ERROR]) is ZoneStatus.ERROR


# --- shadow ---


async def test_shadow_makes_no_calls_but_logs_once_per_change(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    events = async_capture_events(hass, EVENT_LOGBOOK_ENTRY)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", params=PARAMS, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.shadow is True
    assert zone.status is ZoneStatus.SHADOW
    assert world.calls == []
    assert zone.plan is not None
    plan = zone.plan
    assert len(events) == 1
    assert events[0].data["name"] == "Comfort Optimizer"
    assert events[0].data["domain"] == DOMAIN
    message = events[0].data["message"]
    assert message == (
        f"Comfort Optimizer Main: would set {plan.low:.15g}-{plan.high:.15g} ({plan.reason})"
    )
    assert re.fullmatch(r"Comfort Optimizer Main: would set [\d.]+-[\d.]+ \([ -~]+\)", message)

    # The same band again: no new entry.
    await run_cycle(hass, freezer, coordinator, minutes=1)
    assert len(events) == 1

    # A different band: one more.
    world.climate(current_temperature=80)
    await run_cycle(hass, freezer, coordinator)
    assert zone.plan.high != plan.high or zone.plan.low != plan.low
    assert len(events) == 2
    assert world.calls == []


# --- active control ---


async def test_active_hot_afternoon_before_peak_lowers_high(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(
        hass,
        [zone_data()],
        price_mode="schedule",
        rate_periods=[PEAK],
        default_price=0.10,
    )
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.status is ZoneStatus.ACTIVE
    assert zone.plan is not None
    assert zone.plan.reason == "pre-cooling before 18:00 peak"
    service, data = world.climate_calls()[-1]
    assert service == "climate.set_temperature"
    # Below the idle band's high (max 78 minus the 0.5 margin).
    assert data["target_temp_high"] < 78 - zone.plan.margin
    assert data["target_temp_high"] == zone.plan.high


async def test_hands_off_makes_no_calls(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(HANDS_OFF, "on")
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.status is ZoneStatus.HANDS_OFF
    await run_cycle(hass, freezer, coordinator)
    assert world.calls == []

    # Hands-off ends: the state change itself brings a cycle that writes.
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    assert zone.status is not ZoneStatus.HANDS_OFF
    assert world.climate_calls()


async def test_disabled_writes_the_safe_band_once_then_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()
    assert world.climate_calls() == [
        (
            "climate.set_temperature",
            {"hvac_mode": "heat_cool", "target_temp_low": 71.5, "target_temp_high": 76.5},
        )
    ]
    assert zone.status is ZoneStatus.HANDS_OFF
    await run_cycle(hass, freezer, coordinator)
    assert len(world.calls) == 1

    # Persisted.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.enabled is False


# --- stale data ---


async def test_stale_data_writes_the_safe_band_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass.states.async_set(TEMP, "76", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert world.climate_calls()

    hass.states.async_set(TEMP, "unavailable")
    for _ in range(3):  # 45 minutes on the last value
        await run_cycle(hass, freezer, coordinator)
        assert zone.status is not ZoneStatus.STALE_DATA
        assert zone.t_in == 76
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)  # 60 minutes
    assert zone.status is ZoneStatus.STALE_DATA
    assert world.climate_calls() == [
        (
            "climate.set_temperature",
            {"hvac_mode": "heat_cool", "target_temp_low": SAFE[0], "target_temp_high": SAFE[1]},
        )
    ]
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)
    assert len(world.calls) == 1
    assert zone.status is ZoneStatus.STALE_DATA
    assert errors_from(caplog) == []

    # Fresh data again: back in control.
    hass.states.async_set(TEMP, "77", {"unit_of_measurement": UNIT_F})
    await run_cycle(hass, freezer, coordinator)
    assert zone.status is ZoneStatus.LEARNING


async def test_all_temperature_sensors_unavailable_is_stale_after_60_minutes(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass.states.async_set(TEMP, "unavailable")
    hass.states.async_set(TEMP_2, "unknown")
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP, TEMP_2])])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    for _ in range(3):
        assert zone.status is not ZoneStatus.STALE_DATA
        assert zone.status is not ZoneStatus.ERROR
        await run_cycle(hass, freezer, coordinator)
    await run_cycle(hass, freezer, coordinator)
    assert zone.status is ZoneStatus.STALE_DATA
    assert zone.t_in is None
    assert errors_from(caplog) == []
    # Shadow (a new zone): no call even for the safe band.
    assert world.calls == []


async def test_climate_unavailable_is_stale(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(TEMP, "76", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    hass.states.async_set(CLIMATE, "unavailable")
    for _ in range(4):
        await run_cycle(hass, freezer, coordinator)
    assert zone.status is ZoneStatus.STALE_DATA


async def test_write_is_verified_only_once_it_is_five_minutes_old(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.lagging.add(CLIMATE)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert len(world.climate_calls()) == 1

    # A refresh a minute later does not judge the write yet.
    await run_cycle(hass, freezer, coordinator, minutes=1)
    assert len(world.climate_calls()) == 1
    assert zone.comfort_at_risk is False

    # The next cycle does: still not shown, so it is written once more.
    await run_cycle(hass, freezer, coordinator)
    assert len(world.climate_calls()) == 2
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"write_not_applied_{zone.zone_id}") is None

    # Still not shown after the retry: the issue, and comfort at risk.
    await run_cycle(hass, freezer, coordinator)
    assert zone.comfort_at_risk is True
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"write_not_applied_{zone.zone_id}")


# --- manual changes ---


async def test_manual_change_pauses_for_three_hours(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)  # verifies the first write

    world.climate(target_temp_high=72)  # by hand
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert zone.pause_until == dt_util.utcnow() + timedelta(hours=3)
    world.calls.clear()

    for _ in range(11):  # 2 h 45 min
        await run_cycle(hass, freezer, coordinator)
        assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert world.calls == []

    await run_cycle(hass, freezer, coordinator)  # 3 h: resumes, writing at once
    assert zone.pause_until is None
    assert zone.status is ZoneStatus.LEARNING
    service, data = world.climate_calls()[-1]
    assert service == "climate.set_temperature"
    assert data["target_temp_high"] != 72


async def test_resume_button_resumes_early(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(target_temp_high=72)
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    await run_cycle(hass, freezer, coordinator)
    world.calls.clear()

    await settle_debouncer(hass)
    await zone.async_resume()
    await hass.async_block_till_done()

    assert zone.pause_until is None
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert world.climate_calls()[-1][1]["target_temp_high"] != 72


async def test_thermostat_turned_off_by_hand_stays_off_until_turned_on_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)  # verifies the first write

    world.climate(state="off")  # by hand
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert zone.held_off is True
    world.calls.clear()

    for _ in range(24):  # 6 h, well past the 3 h pause
        await run_cycle(hass, freezer, coordinator)
        assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert world.calls == []

    world.climate(state="heat_cool", target_temp_low=70, target_temp_high=75)  # on by hand
    await hass.async_block_till_done()
    assert zone.held_off is False
    assert zone.pause_until == dt_util.utcnow() + timedelta(hours=3)
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert world.calls == []

    for _ in range(12):  # the usual 3 h pause, then it plans again
        await run_cycle(hass, freezer, coordinator)
    assert zone.pause_until is None
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert world.climate_calls()


async def test_resume_button_ends_a_hand_set_off_and_turns_the_hvac_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="off")
    await hass.async_block_till_done()
    assert zone.held_off is True
    await run_cycle(hass, freezer, coordinator)
    world.calls.clear()

    await settle_debouncer(hass)
    await zone.async_resume()
    await hass.async_block_till_done()

    assert zone.held_off is False
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert world.climate_calls()[-1][1]["hvac_mode"] != "off"


async def test_hand_set_off_survives_a_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="off")
    await hass.async_block_till_done()
    world.calls.clear()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    restored = zone_named(entry.runtime_data)
    assert restored.held_off is True
    assert restored.status is ZoneStatus.PAUSED_MANUAL
    assert world.calls == []  # the unload wrote no safe band over the "off"


async def test_disabling_does_not_turn_on_a_thermostat_that_was_turned_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    # Manual detection off (0 hours): the "off" is not held, but disabling
    # still must not start the HVAC.
    entry = make_entry(hass, [zone_data(**{CONF_MANUAL_PAUSE_H: 0})])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="off")
    await hass.async_block_till_done()
    world.calls.clear()

    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()

    assert world.climate_calls() == []


async def test_restart_restores_pause_shadow_and_counters(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)  # outside the 78 max
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(target_temp_high=72)
    await hass.async_block_till_done()
    pause_until = zone.pause_until
    assert pause_until is not None
    minutes = coordinator.minutes_outside_today
    assert minutes == 15
    world.calls.clear()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    # Paused: the unload wrote no safe band over the person's setting.
    assert world.calls == []
    restored = zone_named(entry.runtime_data)
    assert restored is not zone
    assert restored.pause_until == pause_until
    assert restored.shadow is False
    assert restored.status is ZoneStatus.PAUSED_MANUAL
    assert entry.runtime_data.minutes_outside_today == minutes


async def test_shadow_restored_after_restart(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await zone_named(coordinator).async_set_shadow(True)
    await hass.async_block_till_done()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert zone_named(entry.runtime_data).shadow is True


# --- occupancy ---


async def test_unoccupied_band_widens_and_return_is_urgent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(MOTION, "on")
    entry = make_entry(hass, [zone_data(occupancy_sensors=[MOTION])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    occupied_band = world.climate_calls()[-1][1]
    assert zone.occupied is True

    hass.states.async_set(MOTION, "off")
    await hass.async_block_till_done()
    for _ in range(3):  # 45 min: unoccupied after 30
        await settle_debouncer(hass)
        await run_cycle(hass, freezer, coordinator)
    assert zone.occupied is False
    # The 2 F low-confidence setback: limits 68-80 instead of 70-78.
    assert (zone.limits_now.min_temp, zone.limits_now.max_temp) == (68, 80)
    set_back = world.climate_calls()[-1][1]
    assert set_back["target_temp_high"] > occupied_band["target_temp_high"]
    assert set_back["target_temp_low"] < occupied_band["target_temp_low"]
    world.calls.clear()

    # Someone returns 5 minutes later, well inside the 30-minute write interval.
    freezer.tick(timedelta(minutes=5))
    await settle_debouncer(hass)
    hass.states.async_set(MOTION, "on")
    await hass.async_block_till_done()

    assert zone.occupied is True
    assert world.climate_calls() == [("climate.set_temperature", occupied_band)]


# --- humidity ---


async def test_dehumidifier_runs_and_stops_when_windows_open(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(HUMIDITY, "62", {"unit_of_measurement": "%"})
    hass.states.async_set(DEHUM, "off", {"humidity": 50, "min_humidity": 30, "max_humidity": 80})
    hass.states.async_set(WINDOW, "off")
    entry = make_entry(
        hass,
        [zone_data(humidity_sensors=[HUMIDITY], dehumidifier=DEHUM)],
        price_mode="schedule",
        rate_periods=[PEAK],
        default_price=0.10,
        home_window_sensors=[WINDOW],
    )
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.rh_in == 62
    assert world.device_calls(DEHUM) == ["humidifier.set_humidity", "humidifier.turn_on"]
    assert hass.states.get(DEHUM).state == "on"
    world.calls.clear()

    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()

    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert world.device_calls(DEHUM) == ["humidifier.turn_off"]
    # The window machine paused the HVAC and kept its mode.
    assert world.climate_calls() == [("climate.set_hvac_mode", {"hvac_mode": "off"})]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


async def test_humid_cooling_lowers_high_and_slows_the_fan(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(HUMIDITY, "62", {"unit_of_measurement": "%"})
    hass.states.async_set(FAN, "High", {"options": ["Low", "Medium", "High"]})
    entry = make_entry(
        hass,
        [zone_data(humidity_sensors=[HUMIDITY], fan_control=FAN)],
        price_mode="schedule",
        rate_periods=[PEAK],
        default_price=0.10,
    )
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.regime == "cool"
    # 2 F below the plan's high, but not below the 74 F dehumidify floor.
    expected = max(zone.plan.high - 2, 74)
    assert world.climate_calls()[-1][1]["target_temp_high"] == expected
    assert world.device_calls(FAN) == ["select.select_option"]
    assert hass.states.get(FAN).state == "Low"


# --- windows ---


async def test_window_buttons_pause_and_resume_the_hvac(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    await coordinator.async_window_user_action("OPENED")
    assert world.climate_calls() == [("climate.set_hvac_mode", {"hvac_mode": "off"})]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls() == [
        ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"}),
        (
            "climate.set_temperature",
            {
                "hvac_mode": "heat_cool",
                "target_temp_low": zone.plan.low,
                "target_temp_high": zone.plan.high,
            },
        ),
    ]
    assert coordinator.windows.prev_modes == {}


# --- errors ---


async def test_exception_in_one_zone_leaves_the_other_active(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data(), zone_data("Upstairs", CLIMATE_2)])
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    store_zone(
        hass_storage, entry, "Upstairs", params=PARAMS, shadow=False, model_climate=CLIMATE_2
    )
    coordinator = await setup(hass, entry)
    main, upstairs = zone_named(coordinator), zone_named(coordinator, "Upstairs")
    world.calls.clear()

    with patch.object(main, "_async_plan", side_effect=RuntimeError("test failure")):
        await run_cycle(hass, freezer, coordinator)

    assert main.status is ZoneStatus.ERROR
    assert main.last_error == "RuntimeError: test failure"
    assert world.climate_calls(CLIMATE) == [
        (
            "climate.set_temperature",
            {"hvac_mode": "heat_cool", "target_temp_low": SAFE[0], "target_temp_high": SAFE[1]},
        )
    ]
    assert upstairs.status is ZoneStatus.ACTIVE
    assert upstairs.last_error is None

    # It recovers on the next good cycle.
    await run_cycle(hass, freezer, coordinator)
    assert main.status is ZoneStatus.ACTIVE
    assert main.last_error is None


async def test_infeasible_plan_still_applies_and_flags_comfort_at_risk(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    real = zone_module.plan_zone

    def infeasible(inp: Any) -> Any:
        return replace(real(inp), feasible=False)

    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    with patch.object(zone_module, "plan_zone", infeasible):
        coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.comfort_at_risk is True
    assert zone.plan is not None and zone.plan.feasible is False
    _, data = world.climate_calls()[-1]
    assert (data["target_temp_low"], data["target_temp_high"]) == (zone.plan.low, zone.plan.high)


# --- forecast and prices ---


async def test_forecast_gets_a_point_covering_now(
    hass: HomeAssistant, world: World
) -> None:
    world.weather(temp=93)
    world.forecast_start = AFTERNOON + timedelta(hours=1)
    coordinator = await setup(hass, make_entry(hass, [zone_data()]))

    first = coordinator.forecast[0]
    assert first.t == dt_util.as_utc(AFTERNOON)
    assert (first.temp, first.dew_point, first.humidity) == (93, 66, 40)
    assert coordinator.forecast[1].t == dt_util.as_utc(AFTERNOON + timedelta(hours=1))
    assert coordinator.forecast_fallback is False


async def test_forecast_failure_carries_the_outdoor_temperature(
    hass: HomeAssistant, world: World
) -> None:
    world.forecast_fails = True
    world.weather(temp=91)
    coordinator = await setup(hass, make_entry(hass, [zone_data()]))
    zone = zone_named(coordinator)

    assert coordinator.forecast_fallback is True
    assert [p.temp for p in coordinator.forecast] == [91]
    assert zone.plan is not None


async def test_no_outdoor_temperature_is_stale_with_the_safe_band(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.forecast_fails = True
    hass.states.async_set(WEATHER, "unavailable")
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.status is ZoneStatus.STALE_DATA
    assert zone.last_error == "no outdoor temperature"
    assert world.climate_calls() == [
        (
            "climate.set_temperature",
            {"hvac_mode": "heat_cool", "target_temp_low": SAFE[0], "target_temp_high": SAFE[1]},
        )
    ]


async def test_missing_price_sensor_raises_the_issue_until_prices_return(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    entry = make_entry(hass, [zone_data()], price_mode="sensor", price_sensor=PRICE)
    coordinator = await setup(hass, entry)
    registry = ir.async_get(hass)

    assert registry.async_get_issue(DOMAIN, PRICE_ISSUE) is not None
    assert coordinator.prices == [0.0] * 144
    assert zone_named(coordinator).plan is not None

    hass.states.async_set(PRICE, "0.12")
    await hass.async_block_till_done()
    await run_cycle(hass, freezer, coordinator)
    assert registry.async_get_issue(DOMAIN, PRICE_ISSUE) is None
    assert coordinator.prices[0] == 0.12

    hass.states.async_set(PRICE, "unavailable")
    await run_cycle(hass, freezer, coordinator)
    assert registry.async_get_issue(DOMAIN, PRICE_ISSUE) is not None


# --- learning, seeding and stores ---


async def test_new_zone_without_history_is_learning(
    hass: HomeAssistant, world: World
) -> None:
    coordinator = await setup(hass, make_entry(hass, [zone_data()]))
    zone = zone_named(coordinator)

    assert zone.params is None
    assert zone.status is ZoneStatus.LEARNING
    assert zone.plan is not None
    assert zone.plan.margin == 1.5


async def test_seeding_waits_until_started(hass: HomeAssistant, world: World) -> None:
    hass.set_state(CoreState.not_running)
    seed = AsyncMock(return_value=[])
    with patch.object(zone_module, "async_seed_samples", seed):
        coordinator = await setup(hass, make_entry(hass, [zone_data()]))
        assert seed.await_count == 0
        assert zone_named(coordinator).plan is None

        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await hass.async_block_till_done()

    assert seed.await_count == 1
    assert zone_named(coordinator).plan is not None


async def test_samples_are_appended_each_step(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    world.climate(hvac_action="cooling")
    coordinator = await setup(hass, make_entry(hass, [zone_data()]))
    zone = zone_named(coordinator)
    assert zone.samples == []

    await run_cycle(hass, freezer, coordinator)
    assert [s.t for s in zone.samples] == [dt_util.as_utc(AFTERNOON)]
    sample = zone.samples[0]
    assert (sample.t_in, sample.t_out) == (76, 95)
    assert sample.e_cool == pytest.approx(0.75)  # 3 kW for 15 minutes
    assert coordinator.cost_today == pytest.approx(0.75 * 0.15)


async def test_counters_reset_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 23, 30, tzinfo=TZ))
    world.climate(hvac_action="cooling", current_temperature=80)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)

    await run_cycle(hass, freezer, coordinator)  # 23:45
    assert coordinator.cost_today == pytest.approx(0.75 * 0.15)
    assert coordinator.minutes_outside_today == 15
    await run_cycle(hass, freezer, coordinator)  # 00:00: a new day
    assert coordinator.cost_today == 0
    assert coordinator.minutes_outside_today == 15
    await run_cycle(hass, freezer, coordinator)  # 00:15
    assert coordinator.cost_today == pytest.approx(0.75 * 0.15)
    assert coordinator.minutes_outside_today == 30
    assert coordinator.monitor.minutes(None, "month") == 45


async def test_removed_zone_stores_are_deleted_at_setup(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    home_key = f"{DOMAIN}.{entry.entry_id}.home"
    gone_key = f"{DOMAIN}.{entry.entry_id}.gone"
    hass_storage[home_key] = {
        "version": 1,
        "minor_version": 1,
        "key": home_key,
        "data": {"zone_ids": ["gone", *entry.subentries]},
    }
    for key in (gone_key, f"{gone_key}.samples"):
        hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {}}

    await setup(hass, entry)

    assert gone_key not in hass_storage
    assert f"{gone_key}.samples" not in hass_storage
    assert hass_storage[home_key]["data"]["zone_ids"] == list(entry.subentries)


async def test_climate_swap_keeps_the_model_as_low_confidence(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", params=PARAMS, model_climate="climate.test_old")
    caplog.set_level(logging.INFO)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.params == replace(PARAMS, low_confidence=True)
    assert zone.model_low_conf_reason == "climate entity changed"
    assert zone.status is ZoneStatus.LEARNING
    assert sum("climate entity changed" in r.getMessage() for r in caplog.records) == 1


# Flake note: failed once (fit_thermal call_count 2) in a full-suite run that
# crossed local midnight; passes alone and in 4 repeat runs of this file. Not
# reproduced, cause unknown. Suspect a leftover timer or task from an earlier
# test firing the refit a second time; call_args_list was not captured.
async def test_daily_refit_at_0330(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    fitted = replace(PARAMS, rmse=0.2)

    with patch.object(zone_module, "fit_thermal", return_value=fitted) as fit:
        target = datetime(2026, 7, 16, 3, 30, tzinfo=TZ)
        freezer.move_to(target)
        async_fire_time_changed(hass, target)
        await hass.async_block_till_done()

    assert fit.call_count == 1
    assert zone.params == fitted
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"]["data"]
    assert stored["thermal"]["rmse"] == 0.2


# --- unload ---


async def test_unload_writes_the_safe_band(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    await setup(hass, entry)
    world.calls.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert world.climate_calls() == [
        (
            "climate.set_temperature",
            {"hvac_mode": "heat_cool", "target_temp_low": SAFE[0], "target_temp_high": SAFE[1]},
        )
    ]


# --- fix round 1 ---


SAFE_WRITE = (
    "climate.set_temperature",
    {"hvac_mode": "heat_cool", "target_temp_low": SAFE[0], "target_temp_high": SAFE[1]},
)


def temperature_writes(world: World, entity_id: str = CLIMATE) -> list[dict[str, Any]]:
    return [d for s, d in world.climate_calls(entity_id) if s == "climate.set_temperature"]


async def test_restart_with_windows_open_and_no_weather_writes_no_safe_band(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.forecast_fails = True
    hass.states.async_set(WEATHER, "unavailable")
    hass.states.async_set(WINDOW, "on")
    entry = make_entry(hass, [zone_data(window_sensors=[WINDOW])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    # Stale as before, but the open window keeps the HVAC as the window step left it.
    assert zone.status is ZoneStatus.STALE_DATA
    assert temperature_writes(world) == []
    assert all(d == {"hvac_mode": "off"} for _, d in world.climate_calls())

    # The window closes: now the safe band is written.
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "off")
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.STALE_DATA
    assert SAFE_WRITE in world.climate_calls()


async def test_house_open_holds_the_safe_band_on_a_home_inputs_failure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(WINDOW, "off")
    entry = make_entry(hass, [zone_data()], home_window_sensors=[WINDOW])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()
    world.calls.clear()

    with patch.object(
        coordinator_module, "price_points", side_effect=RuntimeError("test prices")
    ):
        await run_cycle(hass, freezer, coordinator)

    assert zone.status is ZoneStatus.ERROR
    assert world.calls == []


async def test_manual_pause_holds_through_an_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(target_temp_high=72)  # by hand
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    world.calls.clear()

    with patch.object(zone, "_async_plan", side_effect=RuntimeError("test failure")):
        await run_cycle(hass, freezer, coordinator)

    assert zone.status is ZoneStatus.ERROR
    assert zone.last_error == "RuntimeError: test failure"
    assert world.calls == []
    assert hass.states.get(CLIMATE).attributes["target_temp_high"] == 72


async def test_home_inputs_failure_is_error_with_the_safe_band(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data(), zone_data("Upstairs", CLIMATE_2)])
    store_zone(hass_storage, entry, "Main", shadow=False)
    store_zone(hass_storage, entry, "Upstairs", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    world.calls.clear()

    with patch.object(
        coordinator_module, "price_points", side_effect=RuntimeError("test prices")
    ):
        await run_cycle(hass, freezer, coordinator)
        await run_cycle(hass, freezer, coordinator)  # once per hold

    for name, climate in (("Main", CLIMATE), ("Upstairs", CLIMATE_2)):
        zone = zone_named(coordinator, name)
        assert zone.status is ZoneStatus.ERROR
        assert zone.last_error == "RuntimeError: test prices"
        assert world.climate_calls(climate) == [SAFE_WRITE]
    assert "Could not read the home inputs" in errors_from(caplog)

    # Back to normal on the next good cycle.
    await run_cycle(hass, freezer, coordinator)
    assert zone_named(coordinator).status is ZoneStatus.LEARNING
    assert zone_named(coordinator).last_error is None


async def test_failing_safe_band_write_is_still_status_error(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    with (
        patch.object(zone, "_async_plan", side_effect=RuntimeError("test failure")),
        patch.object(zone.climate, "apply_safe", side_effect=RuntimeError("test safe")),
    ):
        await run_cycle(hass, freezer, coordinator)
        assert zone.status is ZoneStatus.ERROR
        assert zone.last_error == "RuntimeError: test failure"
        assert zone.has_cycled  # the plan of the first cycle

        # The home inputs failing too: the same.
        with patch.object(
            coordinator_module, "price_points", side_effect=RuntimeError("test prices")
        ):
            await run_cycle(hass, freezer, coordinator)
        assert zone.status is ZoneStatus.ERROR
        assert zone.last_error == "RuntimeError: test prices"
    assert world.calls == []
    assert coordinator.last_update_success is True


async def test_regaining_control_writes_at_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the first write
    written = temperature_writes(world)[-1]

    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.HANDS_OFF
    world.climate(target_temp_high=72)  # by hand while hands-off
    await hass.async_block_till_done()
    world.calls.clear()

    # Well inside the 30-minute write interval and the same plan, but urgent.
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()

    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert temperature_writes(world) == [written]
    assert hass.states.get(CLIMATE).attributes["target_temp_high"] == written["target_temp_high"]

    # The thermostat reports again: it shows our write, so no pause.
    world.climate(current_temperature=75.5)
    await hass.async_block_till_done()
    await run_cycle(hass, freezer, coordinator)
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert zone.pause_until is None


async def test_sampler_stays_bounded_while_it_cannot_sample(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    world.forecast_fails = True
    hass.states.async_set(WEATHER, "unavailable")
    coordinator = await setup(hass, make_entry(hass, [zone_data()]))
    zone = zone_named(coordinator)

    for step in range(12):
        for minute in range(5):
            world.climate(current_temperature=75 + step * 0.1 + minute * 0.01)
        await hass.async_block_till_done()
        await run_cycle(hass, freezer, coordinator)
        assert len(zone.sampler._states[CLIMATE]) <= 1

    assert zone.samples == []


async def test_window_pause_and_resume_failing_in_one_zone_leave_the_other(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data(), zone_data("Upstairs", CLIMATE_2)])
    store_zone(hass_storage, entry, "Main", shadow=False)
    store_zone(hass_storage, entry, "Upstairs", shadow=False)
    coordinator = await setup(hass, entry)
    main = zone_named(coordinator)
    world.calls.clear()

    with patch.object(main.climate, "pause_for_windows", side_effect=RuntimeError("test")):
        await coordinator.async_window_user_action("OPENED")
    assert world.climate_calls(CLIMATE_2) == [("climate.set_hvac_mode", {"hvac_mode": "off"})]
    world.calls.clear()

    with patch.object(main.climate, "resume_after_windows", side_effect=RuntimeError("test")):
        await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls(CLIMATE_2)[0] == (
        "climate.set_hvac_mode",
        {"hvac_mode": "heat_cool"},
    )
    assert world.climate_calls(CLIMATE) == []


async def test_price_issue_left_from_before_a_restart_is_removed(
    hass: HomeAssistant, world: World
) -> None:
    ir.async_create_issue(
        hass,
        DOMAIN,
        PRICE_ISSUE,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=PRICE_ISSUE,
    )
    await setup(hass, make_entry(hass, [zone_data()]))

    assert ir.async_get(hass).async_get_issue(DOMAIN, PRICE_ISSUE) is None


async def test_before_the_first_reading_is_learning_and_says_so(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=None)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.status is ZoneStatus.LEARNING
    assert zone.last_error == "waiting for first reading"
    assert world.calls == []

    world.climate(current_temperature=76)
    await run_cycle(hass, freezer, coordinator)
    assert zone.status is ZoneStatus.ACTIVE
    assert zone.last_error is None


async def test_unload_before_any_cycle_writes_nothing(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.set_state(CoreState.not_running)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    assert zone_named(coordinator).has_cycled is False

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert world.calls == []


async def test_forecast_timeout_takes_the_fallback(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    world.forecast_hangs = True
    cache = inputs_module.ForecastCache()
    task = hass.async_create_task(cache.async_get(hass, WEATHER, dt_util.utcnow()))
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()

    freezer.tick(timedelta(seconds=inputs_module.FORECAST_TIMEOUT + 1))
    async_fire_time_changed(hass, dt_util.utcnow())
    items, unit = await task
    assert (items, unit) == ([], UNIT_F)

    # Not cached: the next call asks again.
    world.forecast_hangs = False
    items, _ = await cache.async_get(hass, WEATHER, dt_util.utcnow())
    assert len(items) == 40


async def test_state_saves_are_entry_tasks_or_in_the_cycle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(MOTION, "on")
    entry = make_entry(hass, [zone_data(occupancy_sensors=[MOTION], unocc_delay_min=15)])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    key = f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"
    await run_cycle(hass, freezer, coordinator)

    with patch.object(hass, "async_create_task", side_effect=AssertionError("untracked")):
        world.climate(target_temp_high=72)  # by hand
        await hass.async_block_till_done()
    assert hass_storage[key]["data"]["state"]["pause_until"] == zone.pause_until.isoformat()

    hass.states.async_set(MOTION, "off")
    await hass.async_block_till_done()
    await run_cycle(hass, freezer, coordinator, minutes=20)
    assert zone.occupied is False
    assert hass_storage[key]["data"]["state"]["occupancy"] == zone._occupancy.to_dict()


async def test_windows_closing_reapplies_the_humidity_adjusted_band(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(HUMIDITY, "62", {"unit_of_measurement": "%"})
    entry = make_entry(
        hass,
        [zone_data(humidity_sensors=[HUMIDITY])],
        price_mode="schedule",
        rate_periods=[PEAK],
        default_price=0.10,
    )
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    adjusted = max(zone.plan.high - 2, 74)
    assert adjusted != zone.plan.high
    assert temperature_writes(world)[-1]["target_temp_high"] == adjusted

    await coordinator.async_window_user_action("OPENED")
    world.calls.clear()
    await coordinator.async_window_user_action("CLOSED")

    assert temperature_writes(world)[-1]["target_temp_high"] == adjusted


def stored_home(hass_storage: dict, entry: MockConfigEntry, data: dict[str, Any]) -> None:
    key = f"{DOMAIN}.{entry.entry_id}.home"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": data}


async def test_malformed_home_state_restores_defaults_with_one_warning(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    hass.set_state(CoreState.not_running)  # no cycle to change the restored values
    entry = make_entry(hass, [zone_data()])
    zone_id = next(iter(entry.subentries))
    stored_home(
        hass_storage,
        entry,
        {
            "zone_ids": [zone_id],
            "enabled": "yes",
            "windows": {"state": "ajar"},
            "monitor": {"date": "yesterday", "cost_today": "lots", "zones": {}},
        },
    )
    coordinator = await setup(hass, entry)

    assert coordinator.enabled is True
    assert coordinator.cost_today == 0.0
    assert coordinator.minutes_outside_today == 0.0
    assert coordinator.windows.to_dict() == coordinator_module.WindowMachine().to_dict()
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "could not be read" in r.getMessage()
    ]
    assert warnings == [
        "Some saved home state could not be read and was reset: "
        "windows, enabled, monitor"
    ]


async def test_home_state_keeps_todays_monitor(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    hass.set_state(CoreState.not_running)
    entry = make_entry(hass, [zone_data()])
    zone_id = next(iter(entry.subentries))
    count = {
        "today": 30,
        "month": 120,
        "last": None,
        "outside": False,
        "incident": None,
        "alerted": False,
    }
    stored_home(
        hass_storage,
        entry,
        {
            "zone_ids": [zone_id],
            "enabled": False,
            "monitor": {"date": "2026-07-15", "cost_today": 1.5, "zones": {zone_id: count}},
        },
    )
    coordinator = await setup(hass, entry)

    assert coordinator.enabled is False
    assert coordinator.cost_today == 1.5
    assert coordinator.minutes_outside_today == 30
    assert zone_named(coordinator).minutes_outside_today == 30
    assert coordinator.monitor.minutes(zone_id, "month") == 120
    assert not any("could not be read" in r.getMessage() for r in caplog.records)


async def test_seeding_fits_and_saves_the_models(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    start = dt_util.as_utc(AFTERNOON) - timedelta(days=1)
    seeded = [
        Sample(
            t=start + k * timedelta(minutes=15),
            t_in=76,
            t_out=90,
            e_cool=0.5,
            e_heat=0.0,
            rh_in=None,
            dew_out=None,
            e_dehum=0.0,
            occupied=None,
        )
        for k in range(8)
    ]
    fitted = replace(PARAMS, rmse=0.25)
    with (
        patch.object(zone_module, "async_seed_samples", AsyncMock(return_value=seeded)),
        patch.object(zone_module, "fit_thermal", return_value=fitted) as fit,
    ):
        entry = make_entry(hass, [zone_data()])
        coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert fit.call_count == 1
    assert fit.call_args.args[0] == seeded
    assert zone.seeding is False
    assert zone.params == fitted
    assert [s.t for s in zone.samples][: len(seeded)] == [s.t for s in seeded]
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"]["data"]
    assert stored["thermal"]["rmse"] == 0.25
    assert stored["state"]["model_climate"] == CLIMATE


# --- fix round 2 ---


async def test_hand_change_while_windows_open_stands_when_they_close(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    await coordinator.async_window_user_action("OPENED")
    await run_cycle(hass, freezer, coordinator)  # verifies the "off" write
    assert zone.status is ZoneStatus.WINDOWS_OPEN

    world.climate(state="cool", temperature=72)  # by hand, windows still open
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    await run_cycle(hass, freezer, coordinator)

    assert world.calls == []
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert hass.states.get(CLIMATE).state == "cool"
    assert coordinator.windows.prev_modes == {}


async def test_regaining_control_rewrites_a_held_safe_band(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.forecast_fails = True
    hass.states.async_set(WEATHER, "unavailable")
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.status is ZoneStatus.STALE_DATA
    assert world.climate_calls() == [SAFE_WRITE]
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies it
    assert world.climate_calls() == [SAFE_WRITE]

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    world.climate(target_temp_high=72)  # by hand while hands-off
    await hass.async_block_till_done()
    world.calls.clear()

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()

    assert zone.status is ZoneStatus.STALE_DATA
    assert world.climate_calls() == [SAFE_WRITE]
    assert zone.pause_until is None


async def test_control_loss_shorter_than_a_cycle_is_not_missed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the first write
    written = temperature_writes(world)[-1]

    # A refresh now starts the debouncer's cooldown: the next requests wait.
    await settle_debouncer(hass)
    await coordinator.async_request_refresh()
    await hass.async_block_till_done()
    world.calls.clear()

    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    world.climate(target_temp_high=72)  # by hand during the brief hands-off
    await hass.async_block_till_done()
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    assert zone.pause_until is None
    assert world.calls == []

    await settle_debouncer(hass)  # the one cycle, already back in control

    assert zone.pause_until is None
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert temperature_writes(world) == [written]


async def test_brief_disable_is_not_missed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator, minutes=6)
    written = temperature_writes(world)[-1]

    with patch.object(coordinator, "async_request_refresh", AsyncMock()):
        await coordinator.async_set_enabled(False)  # writes the safe band
        world.climate(target_temp_high=72)  # by hand while disabled
        await hass.async_block_till_done()
        await coordinator.async_set_enabled(True)
    assert zone.pause_until is None
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator, minutes=1)
    assert zone.status is not ZoneStatus.PAUSED_MANUAL
    assert temperature_writes(world) == [written]


async def test_zone_with_its_own_window_open_stays_paused_at_resume(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    hass.states.async_set(WINDOW, "off")
    entry = make_entry(
        hass, [zone_data(window_sensors=[WINDOW]), zone_data("Upstairs", CLIMATE_2)]
    )
    store_zone(hass_storage, entry, "Main", shadow=False)
    store_zone(hass_storage, entry, "Upstairs", shadow=False)
    coordinator = await setup(hass, entry)
    main = zone_named(coordinator)

    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")  # Main's own sensor: only Main pauses
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).state == "off"
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    await coordinator.async_window_user_action("OPENED")  # the whole house
    assert hass.states.get(CLIMATE_2).state == "off"
    world.calls.clear()

    # The house closes while Main's own sensor is still on: Main stays paused.
    await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls(CLIMATE) == []
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}

    # Main's own sensor closes: its cycle writes the plan (setting the mode),
    # so the stored mode is dropped and not written again.
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "off")
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert [s for s, _ in world.climate_calls()] == ["climate.set_temperature"]
    assert coordinator.windows.prev_modes == {}


async def test_unreadable_window_state_on_a_home_failure_holds(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    with patch.object(coordinator, "_home_open", side_effect=RuntimeError("test windows")):
        await run_cycle(hass, freezer, coordinator)

    assert zone.status is ZoneStatus.ERROR
    assert zone.last_error == "RuntimeError: test windows"
    assert world.calls == []
    assert "Could not read the window state" in errors_from(caplog)


# --- fix round 3 ---


async def open_and_verify(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, coordinator: HomeCoordinator
) -> None:
    """Open the windows by the button, then verify the "off" write."""
    await coordinator.async_window_user_action("OPENED")
    await run_cycle(hass, freezer, coordinator)
    assert hass.states.get(CLIMATE).state == "off"


async def test_regain_while_windows_open_turns_off_again_and_sees_hand_changes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    await open_and_verify(hass, freezer, coordinator)
    stored = dict(coordinator.windows.prev_modes)

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    world.climate(state="cool", temperature=73)  # by hand while hands-off
    await hass.async_block_till_done()
    world.calls.clear()
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")  # the regain cycle: windows still open
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert world.climate_calls() == [OFF_WRITE]  # turned off again
    assert coordinator.windows.prev_modes == stored  # the original mode kept
    assert zone.pause_until is None
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the "off"
    world.calls.clear()

    # A report of the written settings is not a hand change; a new change is.
    world.climate(state="off", current_temperature=75)
    await hass.async_block_till_done()
    assert zone.pause_until is None
    world.climate(state="cool", temperature=70)  # by hand
    await hass.async_block_till_done()
    assert zone.pause_until is not None

    await coordinator.async_window_user_action("CLOSED")
    await run_cycle(hass, freezer, coordinator)
    assert world.calls == []
    assert zone.status is ZoneStatus.PAUSED_MANUAL
    assert hass.states.get(CLIMATE).attributes["temperature"] == 70


async def test_pause_ending_while_windows_open_still_sees_hand_changes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(target_temp_high=72)  # by hand: a 3 h pause
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    await coordinator.async_window_user_action("OPENED")

    await run_cycle(hass, freezer, coordinator, minutes=180)  # the pause ends, windows open
    assert zone.pause_until is None
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert world.climate_calls()[-1] == OFF_WRITE  # now paused for the windows
    await run_cycle(hass, freezer, coordinator)  # verifies the "off"
    world.calls.clear()

    world.climate(state="cool", temperature=70)  # by hand
    await hass.async_block_till_done()
    assert zone.pause_until is not None

    await coordinator.async_window_user_action("CLOSED")
    await run_cycle(hass, freezer, coordinator)
    assert world.calls == []
    assert zone.status is ZoneStatus.PAUSED_MANUAL


async def test_resume_press_while_windows_open_still_sees_hand_changes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    await open_and_verify(hass, freezer, coordinator)
    world.climate(state="cool", temperature=72)  # by hand
    await hass.async_block_till_done()
    assert zone.pause_until is not None

    await settle_debouncer(hass)
    await zone.async_resume()  # pressed while the windows are open: off again
    await hass.async_block_till_done()
    assert zone.pause_until is None
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert world.climate_calls()[-1] == OFF_WRITE
    await run_cycle(hass, freezer, coordinator)  # verifies the "off"
    world.calls.clear()

    world.climate(state="cool", temperature=70)  # by hand again
    await hass.async_block_till_done()
    assert zone.pause_until is not None

    await coordinator.async_window_user_action("CLOSED")
    await run_cycle(hass, freezer, coordinator)
    assert world.calls == []
    assert zone.status is ZoneStatus.PAUSED_MANUAL


async def own_window_left_paused(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> tuple[HomeCoordinator, ZoneRuntime]:
    """Main paused by its own window sensor (the window machine stays closed)."""
    hass.states.async_set(WINDOW, "off")
    entry = make_entry(hass, [zone_data(window_sensors=[WINDOW])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    main = zone_named(coordinator)
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()
    assert coordinator.windows.state == "closed"
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    world.calls.clear()
    await settle_debouncer(hass)
    return coordinator, main


async def test_zone_left_paused_that_does_not_act_resumes_with_its_stored_mode(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    coordinator, main = await own_window_left_paused(hass, world, hass_storage)

    with patch.object(main, "_async_act", AsyncMock()):
        hass.states.async_set(WINDOW, "off")
        await hass.async_block_till_done()

    calls = world.climate_calls()
    assert calls[0] == ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})
    assert [s for s, _ in calls[1:]] == ["climate.set_temperature"]
    assert coordinator.windows.prev_modes == {}


async def test_late_resume_runs_even_when_the_window_advice_fails(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    coordinator, main = await own_window_left_paused(hass, world, hass_storage)

    with (
        patch.object(main, "_async_act", AsyncMock()),
        patch.object(coordinator_module, "open_favorable", side_effect=RuntimeError("test")),
    ):
        hass.states.async_set(WINDOW, "off")
        await hass.async_block_till_done()

    assert ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"}) in world.climate_calls()
    assert coordinator.windows.prev_modes == {}


async def test_error_zone_keeps_its_release_after_a_regain(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    with patch.object(ZoneRuntime, "_async_plan", side_effect=RuntimeError("test failure")):
        coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.status is ZoneStatus.ERROR
    assert zone.plan is None
    assert world.climate_calls() == [SAFE_WRITE]

    zone.mark_urgent()  # a regain re-arms the safe band
    assert zone.has_cycled is True
    world.calls.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert world.climate_calls() == [SAFE_WRITE]


async def test_zone_switched_to_shadow_while_windows_paused_gets_its_mode_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    await coordinator.async_window_user_action("OPENED")
    assert hass.states.get(CLIMATE).state == "off"

    await settle_debouncer(hass)
    await zone.async_set_shadow(True)
    await hass.async_block_till_done()
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls() == [("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})]
    assert coordinator.windows.prev_modes == {}


# --- fix round 4: pending writes, the urgent flag after the windows, shadow off ---


async def brief_hands_off(hass: HomeAssistant) -> None:
    """Hands-off on, then off: control is regained."""
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()


def write_issue(hass: HomeAssistant, zone: ZoneRuntime) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"write_not_applied_{zone.zone_id}")


OFF_WRITE = ("climate.set_hvac_mode", {"hvac_mode": "off"})


async def test_regain_keeps_a_pending_windows_off_and_resumes_at_close(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.lagging.add(CLIMATE)  # a cloud thermostat: the "off" shows later
    await coordinator.async_window_user_action("OPENED")
    assert hass.states.get(CLIMATE).state == "heat_cool"

    await brief_hands_off(hass)  # the regain cycle holds: windows open
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert zone.climate.last_written.mode == "off"  # still pending, not adopted

    # The cloud poll now shows the "off", in a context that is not ours.
    world.lagging.clear()
    world.climate(state="off")
    await hass.async_block_till_done()
    assert zone.pause_until is None
    await run_cycle(hass, freezer, coordinator)  # verifies the "off"
    assert zone.pause_until is None
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert len(temperature_writes(world)) == 1
    await run_cycle(hass, freezer, coordinator)
    assert zone.pause_until is None
    assert zone.status is not ZoneStatus.PAUSED_MANUAL


async def test_regain_does_not_take_an_ignored_off_as_applied(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.lagging.add(CLIMATE)  # ignores every call
    await coordinator.async_window_user_action("OPENED")
    await brief_hands_off(hass)
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)  # not shown: retried once
    assert world.climate_calls() == [OFF_WRITE]
    assert write_issue(hass, zone) is None
    await run_cycle(hass, freezer, coordinator)  # still not shown: the issue
    assert write_issue(hass, zone) is not None
    assert zone.comfort_at_risk is True


async def test_verify_retry_on_the_regain_cycle_is_not_overwritten(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.lagging.add(CLIMATE)
    await coordinator.async_window_user_action("OPENED")
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=6))  # the "off" is now due for verifying
    world.calls.clear()

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")  # the regain cycle retries the "off"
    await hass.async_block_till_done()
    assert world.climate_calls() == [OFF_WRITE]
    assert zone.climate.last_written.mode == "off"

    await run_cycle(hass, freezer, coordinator)  # still not shown: the issue
    assert write_issue(hass, zone) is not None


async def test_windows_close_write_clears_the_urgent_flag(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    await open_and_verify(hass, freezer, coordinator)
    await brief_hands_off(hass)  # regained while open: the next write is urgent
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    assert len(temperature_writes(world)) == 1
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)  # same plan, inside the write interval
    assert temperature_writes(world) == []


async def test_shadow_off_is_a_regain(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the first write
    written = temperature_writes(world)[-1]

    await settle_debouncer(hass)
    await zone.async_set_shadow(True)
    await hass.async_block_till_done()
    world.climate(target_temp_high=72)  # by hand while in shadow
    await hass.async_block_till_done()
    world.calls.clear()

    with patch.object(zone, "_request_refresh", AsyncMock()):
        await zone.async_set_shadow(False)
    # A report before the next cycle is not judged against the old baseline.
    world.climate(current_temperature=75.5)
    await hass.async_block_till_done()
    assert zone.pause_until is None

    await run_cycle(hass, freezer, coordinator, minutes=1)  # urgent, same plan
    assert temperature_writes(world) == [written]
    assert zone.pause_until is None
    assert zone.status is not ZoneStatus.PAUSED_MANUAL


async def test_shadow_off_while_windows_open_pauses_the_zone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.shadow is True
    await run_cycle(hass, freezer, coordinator)
    world.climate(target_temp_high=72)  # set by hand while in shadow
    await hass.async_block_till_done()
    await coordinator.async_window_user_action("OPENED")  # shadow: no "off"
    assert world.climate_calls() == []

    await settle_debouncer(hass)
    await zone.async_set_shadow(False)  # this cycle pauses it for the open windows
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    assert zone.climate.last_written.mode == "off"
    await run_cycle(hass, freezer, coordinator)  # verifies the "off": no second call
    assert world.climate_calls() == [OFF_WRITE]

    world.climate(state="cool", temperature=70)  # by hand
    await hass.async_block_till_done()
    assert zone.pause_until is not None


# --- Task 14 leftovers (Task 15 pre-step) ---


async def test_pending_write_is_verified_while_stale(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(TEMP, "76", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])])
    # A learned model, so the plan's band differs from the safe band.
    store_zone(hass_storage, entry, "Main", params=PARAMS, shadow=False, model_climate=CLIMATE)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the first write
    assert temperature_writes(world)[-1] != SAFE_WRITE[1]
    world.lagging.add(CLIMATE)  # the safe band will not show
    hass.states.async_set(TEMP, "unavailable")
    for _ in range(4):  # stale at 60 minutes: the safe band, pending
        await run_cycle(hass, freezer, coordinator)
    assert zone.status is ZoneStatus.STALE_DATA
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)  # still stale: verified, retried once
    assert world.climate_calls() == [SAFE_WRITE]
    assert write_issue(hass, zone) is None
    await run_cycle(hass, freezer, coordinator)  # still not shown: the issue
    assert write_issue(hass, zone) is not None
    assert len(world.climate_calls()) == 1


async def test_pending_write_is_verified_without_an_outdoor_temperature(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.forecast_fails = True
    world.lagging.add(CLIMATE)
    hass.states.async_set(WEATHER, "unavailable")
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.last_error == "no outdoor temperature"
    assert world.climate_calls() == [SAFE_WRITE]
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)
    assert world.climate_calls() == [SAFE_WRITE]
    await run_cycle(hass, freezer, coordinator)
    assert write_issue(hass, zone) is not None


async def test_pending_write_is_verified_before_the_first_reading(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=None)
    world.lagging.add(CLIMATE)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await coordinator.async_window_user_action("OPENED")
    assert world.climate_calls() == [OFF_WRITE]
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator)
    assert zone.last_error == "waiting for first reading"
    assert world.climate_calls() == [OFF_WRITE]
    await run_cycle(hass, freezer, coordinator)
    assert write_issue(hass, zone) is not None


async def test_regain_while_windows_open_pauses_over_a_pending_band(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.lagging.add(CLIMATE)  # the band write stays pending
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert len(temperature_writes(world)) == 1
    freezer.tick(timedelta(minutes=6))  # the band is due for verifying

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await coordinator.async_window_user_action("OPENED")  # no control: no "off" yet
    world.calls.clear()
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")  # the regain cycle, windows open
    await hass.async_block_till_done()

    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    assert zone.climate.last_written.mode == "off"
    assert zone.status is ZoneStatus.WINDOWS_OPEN


async def test_windows_pause_skips_a_manually_paused_zone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="cool", temperature=72)  # by hand: a 3 h pause
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    world.calls.clear()

    await coordinator.async_window_user_action("OPENED")
    assert world.calls == []
    assert coordinator.windows.prev_modes == {}
    assert hass.states.get(CLIMATE).state == "cool"

    await coordinator.async_window_user_action("CLOSED")
    await run_cycle(hass, freezer, coordinator)
    assert world.calls == []
    assert zone.status is ZoneStatus.PAUSED_MANUAL


# --- Task 15 fix round 1 ---


async def test_manual_pause_ending_while_open_pauses_once_and_resumes_at_close(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="cool", temperature=72)  # by hand: a 3 h pause
    await hass.async_block_till_done()
    await coordinator.async_window_user_action("OPENED")  # paused zone: skipped
    world.calls.clear()

    for _ in range(11):  # still in the pause: the AC is left as the user set it
        await run_cycle(hass, freezer, coordinator)
    assert world.calls == []
    await run_cycle(hass, freezer, coordinator)  # 3 h: the pause ends, windows open
    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "cool"}
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)
    assert world.climate_calls() == [OFF_WRITE]  # turned off once
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls()[0] == ("climate.set_hvac_mode", {"hvac_mode": "cool"})
    assert hass.states.get(CLIMATE).state != "off"
    assert coordinator.windows.prev_modes == {}


async def test_window_tap_while_unloading_is_ignored(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    world.calls.clear()

    await coordinator.async_window_user_action("OPENED")

    assert world.calls == []
    assert coordinator.windows.state == "closed"


# --- Task 19b: comfort-protecting writes skip the write interval ---


class FixedPlan:
    """Replaces the planner's band (and feasibility) with set values."""

    def __init__(self) -> None:
        self.band = SAFE
        self.feasible = True
        self._real = zone_module.plan_zone

    def __call__(self, inp: Any) -> Any:
        low, high = self.band
        return replace(self._real(inp), low=low, high=high, feasible=self.feasible)


async def fixed_plan_zone(
    hass: HomeAssistant, world: World, hass_storage: dict, plan: FixedPlan
) -> tuple[HomeCoordinator, ZoneRuntime]:
    """A controlled zone whose first band is written at setup (inside its limits)."""
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert temperature_writes(world)[-1]["target_temp_low"] == SAFE[0]
    world.calls.clear()
    return coordinator, zone


async def test_outside_the_limits_a_changed_band_is_written_within_the_interval(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    plan = FixedPlan()
    with patch.object(zone_module, "plan_zone", plan):
        coordinator, zone = await fixed_plan_zone(hass, world, hass_storage, plan)
        world.climate(current_temperature=80)  # above the 78 F limit
        await hass.async_block_till_done()
        plan.band = (70, 74)

        await run_cycle(hass, freezer, coordinator)  # 15 minutes after the last write

    assert zone.t_in == 80
    assert temperature_writes(world) == [
        {"hvac_mode": "heat_cool", "target_temp_low": 70, "target_temp_high": 74}
    ]


async def test_comfort_at_risk_writes_a_changed_band_within_the_interval(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    plan = FixedPlan()
    with patch.object(zone_module, "plan_zone", plan):
        coordinator, zone = await fixed_plan_zone(hass, world, hass_storage, plan)
        plan.band, plan.feasible = (70, 74), False

        await run_cycle(hass, freezer, coordinator)

    assert zone.t_in == 76  # inside the limits
    assert zone.comfort_at_risk is True
    assert temperature_writes(world) == [
        {"hvac_mode": "heat_cool", "target_temp_low": 70, "target_temp_high": 74}
    ]


async def test_outside_the_limits_an_unchanged_band_is_not_rewritten(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    plan = FixedPlan()
    with patch.object(zone_module, "plan_zone", plan):
        coordinator, zone = await fixed_plan_zone(hass, world, hass_storage, plan)
        world.climate(current_temperature=80)
        await hass.async_block_till_done()
        plan.band = (SAFE[0] + 0.5, SAFE[1] + 0.5)  # under the 1 F minimum change

        for _ in range(3):
            await run_cycle(hass, freezer, coordinator)

    assert zone.t_in == 80
    assert world.calls == []


async def test_inside_the_limits_and_not_at_risk_the_interval_holds(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    plan = FixedPlan()
    with patch.object(zone_module, "plan_zone", plan):
        coordinator, zone = await fixed_plan_zone(hass, world, hass_storage, plan)
        plan.band = (70, 74)

        await run_cycle(hass, freezer, coordinator)  # 15 minutes: waits
        assert zone.comfort_at_risk is False
        assert world.calls == []
        await run_cycle(hass, freezer, coordinator)  # 30 minutes: written

    assert temperature_writes(world) == [
        {"hvac_mode": "heat_cool", "target_temp_low": 70, "target_temp_high": 74}
    ]


# --- final review: delayed saves are flushed at unload and cancelled at removal (I2) ---


def stored_sample_times(hass_storage: dict, entry: MockConfigEntry, zone_id: str) -> list[str]:
    stored = hass_storage.get(f"{DOMAIN}.{entry.entry_id}.{zone_id}.samples")
    return [] if stored is None else [row[0] for row in stored["data"]["samples"]]


async def fire_old_save_delay(hass: HomeAssistant) -> None:
    """Let the old 60 s samples save delay run out."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()


async def test_reload_with_a_samples_save_pending_keeps_the_newest_sample(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    newest = zone.samples[-1].t.isoformat()
    assert newest not in stored_sample_times(hass_storage, entry, zone.zone_id)  # pending

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert stored_sample_times(hass_storage, entry, zone.zone_id)[-1] == newest

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert newest in [s.t.isoformat() for s in zone_named(entry.runtime_data).samples]


async def test_removing_the_entry_with_a_save_pending_leaves_no_file(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)  # a samples save is pending

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    await fire_old_save_delay(hass)

    assert not [key for key in hass_storage if key.startswith(f"{DOMAIN}.{entry.entry_id}")]


async def test_removing_a_zone_with_a_save_pending_leaves_no_file(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data(), zone_data("Upstairs", CLIMATE_2)])
    coordinator = await setup(hass, entry)
    gone = zone_named(coordinator, "Upstairs").zone_id
    kept = zone_named(coordinator).zone_id
    await run_cycle(hass, freezer, coordinator)  # samples saves are pending

    assert hass.config_entries.async_remove_subentry(entry, gone)
    await hass.async_block_till_done()
    await fire_old_save_delay(hass)

    prefix = f"{DOMAIN}.{entry.entry_id}"
    assert f"{prefix}.{gone}" not in hass_storage
    assert f"{prefix}.{gone}.samples" not in hass_storage
    assert f"{prefix}.{kept}.samples" in hass_storage


# --- final review M1: each sampled step is priced at its start ---


def peak_at(start: str, end: str) -> dict[str, Any]:
    return {**PEAK, "weekdays": [0, 1, 2, 3, 4], "start": start, "end": end}


async def test_cost_prices_each_step_at_the_rate_in_force_at_its_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    # Friday 2026-07-17; a weekday peak from 13:30 (a boundary inside an hour).
    freezer.move_to(datetime(2026, 7, 17, 13, 5, tzinfo=TZ))
    world.climate(hvac_action="cooling")  # 0.75 kWh per full step
    entry = make_entry(
        hass,
        [zone_data()],
        price_mode="schedule",
        rate_periods=[peak_at("13:30:00", "14:00:00")],
        default_price=0.10,
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.samples == []  # nothing recorded before setup

    freezer.move_to(datetime(2026, 7, 17, 14, 5, tzinfo=TZ))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    steps = [dt_util.as_local(s.t).strftime("%H:%M") for s in zone.samples]
    assert steps == ["13:00", "13:15", "13:30", "13:45"]
    prices = [coordinator._price_at(s.t) for s in zone.samples]
    assert prices == [0.10, 0.10, 0.40, 0.40]
    kwh = [s.e_cool for s in zone.samples]
    assert kwh[1:] == pytest.approx([0.75] * 3)  # cooling throughout
    assert coordinator.cost_today == pytest.approx(sum(e * p for e, p in zip(kwh, prices)))


async def test_cost_of_fridays_last_step_is_not_priced_from_saturday(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    freezer.move_to(datetime(2026, 7, 17, 23, 50, tzinfo=TZ))  # Friday
    entry = make_entry(
        hass,
        [zone_data()],
        price_mode="schedule",
        rate_periods=[peak_at("23:30:00", "00:00:00")],  # weekdays only
        default_price=0.10,
    )
    coordinator = await setup(hass, entry)

    freezer.move_to(datetime(2026, 7, 18, 0, 5, tzinfo=TZ))  # Saturday
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator._price_at(datetime(2026, 7, 17, 23, 45, tzinfo=TZ)) == 0.40
    assert coordinator._price_at(datetime(2026, 7, 18, 0, 0, tzinfo=TZ)) == 0.10


async def test_sensor_prices_starting_now_still_price_the_last_step(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    """A price sensor whose list starts at the current hour (no earlier points)."""

    def from_hour(price_now: float, later: float) -> dict[str, Any]:
        hour = dt_util.now().replace(minute=0, second=0, microsecond=0)
        items = [{"start": hour.isoformat(), "price": price_now}]
        items += [
            {"start": (hour + timedelta(hours=h)).isoformat(), "price": later}
            for h in range(1, 40)
        ]
        return {"forecast": items}

    freezer.move_to(datetime(2026, 7, 17, 13, 50, tzinfo=TZ))
    hass.states.async_set(PRICE, "0.40", from_hour(0.40, 0.10))
    entry = make_entry(hass, [zone_data()], price_mode="sensor", price_sensor=PRICE)
    coordinator = await setup(hass, entry)

    freezer.move_to(datetime(2026, 7, 17, 14, 5, tzinfo=TZ))
    hass.states.async_set(PRICE, "0.10", from_hour(0.10, 0.10))
    await hass.async_block_till_done()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator._price_at(datetime(2026, 7, 17, 13, 45, tzinfo=TZ)) == 0.40


async def test_cost_price_points_stay_bounded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    """Earlier points come from the last cycle's list only, not every earlier one."""

    def from_hour() -> dict[str, Any]:
        hour = dt_util.now().replace(minute=0, second=0, microsecond=0)
        return {
            "forecast": [
                {"start": (hour + timedelta(hours=h)).isoformat(), "price": 0.2}
                for h in range(40)
            ]
        }

    hass.states.async_set(PRICE, "0.2", from_hour())
    entry = make_entry(hass, [zone_data()], price_mode="sensor", price_sensor=PRICE)
    coordinator = await setup(hass, entry)
    for _ in range(12):  # 3 hours; the list moves on every hour
        freezer.tick(timedelta(minutes=15))
        hass.states.async_set(PRICE, "0.2", from_hour())
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert len(coordinator._cost_points) <= 41


# --- final review M2: the home store delays monitor churn ---


def home_saved(hass_storage: dict, entry: MockConfigEntry) -> dict[str, Any]:
    return hass_storage[f"{DOMAIN}.{entry.entry_id}.home"]["data"]


async def test_home_store_delays_monitor_churn_by_30_seconds(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)  # outside the limits: the monitor counts
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    assert home_saved(hass_storage, entry)["monitor"] != coordinator.monitor.to_dict()

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=29))
    await hass.async_block_till_done()
    assert home_saved(hass_storage, entry)["monitor"] != coordinator.monitor.to_dict()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=31))
    await hass.async_block_till_done()
    assert home_saved(hass_storage, entry)["monitor"] == coordinator.monitor.to_dict()


async def test_home_state_changes_are_saved_at_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)  # monitor churn pending

    await coordinator.async_window_user_action("OPENED")
    saved = home_saved(hass_storage, entry)
    assert saved["windows"]["state"] == "open"
    assert saved["windows"]["prev_modes"] == {zone.zone_id: "heat_cool"}
    assert saved["monitor"] == coordinator.monitor.to_dict()  # written with it

    await coordinator.async_set_enabled(False)
    assert home_saved(hass_storage, entry)["enabled"] is False


async def test_unload_writes_the_pending_home_save(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    await run_cycle(hass, freezer, coordinator)
    minutes = coordinator.monitor.to_dict()["zones"]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert home_saved(hass_storage, entry)["monitor"]["zones"] == minutes


# --- final review M4: turning shadow on leaves the safe band ---


async def active_zone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict
) -> tuple[HomeCoordinator, ZoneRuntime]:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    await settle_debouncer(hass)
    return coordinator, zone_named(coordinator)


async def test_shadow_on_writes_the_safe_band_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    coordinator, zone = await active_zone(hass, freezer, hass_storage)
    world.calls.clear()

    await zone.async_set_shadow(True)
    await hass.async_block_till_done()
    assert world.climate_calls() == [SAFE_WRITE]
    assert zone.shadow is True

    await run_cycle(hass, freezer, coordinator)
    await zone.async_set_shadow(True)  # already on: nothing
    await hass.async_block_till_done()
    assert world.climate_calls() == [SAFE_WRITE]


@pytest.mark.parametrize("hold", ["windows", "manual", "hands_off", "disabled"])
async def test_shadow_on_writes_no_safe_band_over_a_hold(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
    hold: str,
) -> None:
    coordinator, zone = await active_zone(hass, freezer, hass_storage)
    if hold == "windows":
        await coordinator.async_window_user_action("OPENED")
    elif hold == "manual":
        world.climate(target_temp_high=72)  # by hand
        await hass.async_block_till_done()
        assert zone.pause_until is not None
    elif hold == "hands_off":
        hass.states.async_set(HANDS_OFF, "on")
    else:
        await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    world.calls.clear()

    await zone.async_set_shadow(True)
    await hass.async_block_till_done()

    assert SAFE_WRITE not in world.climate_calls()


# --- final review M7: a swapped thermostat stays cautious for 7 days of samples ---


def sample_at(t: datetime) -> Sample:
    return Sample(
        t=t,
        t_in=75.0,
        t_out=90.0,
        e_cool=0.0,
        e_heat=0.0,
        rh_in=None,
        dew_out=None,
        e_dehum=0.0,
        occupied=None,
    )


async def test_swapped_climate_stays_cautious_until_672_samples_since_the_swap(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(
        hass_storage, entry, "Main", params=PARAMS, model_climate="climate.test_old", shadow=False
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    key = f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"
    swapped = dt_util.utcnow()
    assert zone.status is ZoneStatus.LEARNING
    assert hass_storage[key]["data"]["state"]["climate_swapped_at"] == swapped.isoformat()

    # The refit trusts the fit (status no longer learning, as Task 17 ruled)...
    with patch.object(zone_module, "fit_thermal", return_value=PARAMS):
        await coordinator._async_refit(dt_util.now())
    await run_cycle(hass, freezer, coordinator)
    assert zone.params == PARAMS
    assert zone.status is ZoneStatus.ACTIVE
    # ...but the planner keeps the cautious margin: under 672 samples since the swap.
    assert zone.plan is not None
    assert zone.plan.margin == 1.5
    assert hass_storage[key]["data"]["state"]["climate_swapped_at"] == swapped.isoformat()

    # 7 days of samples since the swap.
    zone.climate_swapped_at = swapped - timedelta(days=8)
    zone.samples = [sample_at(swapped - timedelta(days=8) + k * timedelta(minutes=15))
                    for k in range(672)]
    await run_cycle(hass, freezer, coordinator)

    assert zone.plan.margin < 1.5
    assert zone.climate_swapped_at is None
    assert hass_storage[key]["data"]["state"]["climate_swapped_at"] is None


async def test_swap_time_survives_a_restart_and_reset_learning_clears_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    swapped = dt_util.utcnow() - timedelta(days=2)
    store_zone(
        hass_storage,
        entry,
        "Main",
        params=PARAMS,
        model_climate=CLIMATE,
        shadow=False,
        climate_swapped_at=swapped.isoformat(),
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    assert zone.climate_swapped_at == swapped
    assert zone.status is ZoneStatus.ACTIVE
    assert zone.plan is not None
    assert zone.plan.margin == 1.5

    await zone.async_reset_learning()
    await hass.async_block_till_done()
    assert zone.climate_swapped_at is None

# --- re-review residuals ---


async def test_regain_turns_off_a_zone_seen_off_then_turned_on_by_hand_to_its_old_mode(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.lagging.add(CLIMATE)
    await coordinator.async_window_user_action("OPENED")
    await run_cycle(hass, freezer, coordinator, minutes=6)  # not shown: retried once
    assert zone.climate.last_written.mode == "off"
    assert write_issue(hass, zone) is None

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    world.lagging.clear()
    world.climate(state="off")  # the "off" shows at last
    await hass.async_block_till_done()
    world.climate(state="heat_cool")  # then on by hand, to the mode it had
    await hass.async_block_till_done()
    world.calls.clear()
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")  # control returns, windows still open
    await hass.async_block_till_done()

    assert world.climate_calls() == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the new "off"
    assert write_issue(hass, zone) is None


async def test_unload_releases_the_live_stores(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    live = hass.data[f"{DOMAIN}_live_stores"]
    assert [k for k in live if k.startswith(f"{DOMAIN}.{entry.entry_id}.")]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert not [k for k in live if k.startswith(f"{DOMAIN}.{entry.entry_id}.")]

# --- residual review round 2 ---


async def test_regain_turns_off_a_zone_whose_retried_off_showed_during_the_call(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    world.lagging.add(CLIMATE)
    await coordinator.async_window_user_action("OPENED")  # not shown
    world.lagging.clear()
    await run_cycle(hass, freezer, coordinator, minutes=6)  # the retry shows inside its call
    assert hass.states.get(CLIMATE).state == "off"
    assert zone.climate.last_written.mode == "off"

    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    world.climate(state="heat_cool")  # on by hand, to the mode it had
    await hass.async_block_till_done()
    world.calls.clear()
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")  # control returns, windows still open
    await hass.async_block_till_done()

    assert world.climate_calls() == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    await run_cycle(hass, freezer, coordinator, minutes=6)  # verifies the new "off"
    assert write_issue(hass, zone) is None
    assert world.climate_calls() == [OFF_WRITE]  # no re-send


async def test_a_seed_finishing_during_unload_leaves_no_file_after_removal(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    start = dt_util.as_utc(AFTERNOON) - timedelta(days=1)
    seeded = [
        Sample(
            t=start + k * timedelta(minutes=15),
            t_in=76,
            t_out=90,
            e_cool=0.5,
            e_heat=0.0,
            rh_in=None,
            dew_out=None,
            e_dehum=0.0,
            occupied=None,
        )
        for k in range(8)
    ]
    gate = asyncio.Event()

    async def slow_seed(*_args: Any) -> list[Sample]:
        await gate.wait()
        return seeded

    flush = ZoneRuntime.async_flush

    async def flush_then_the_seed_finishes(self: ZoneRuntime) -> None:
        await flush(self)
        gate.set()
        for _ in range(20):
            await asyncio.sleep(0)

    with (
        patch.object(zone_module, "async_seed_samples", slow_seed),
        patch.object(zone_module, "fit_thermal", return_value=PARAMS),
    ):
        entry = make_entry(hass, [zone_data()])
        coordinator = await setup(hass, entry)
        zone_id = zone_named(coordinator).zone_id
        with patch.object(ZoneRuntime, "async_flush", flush_then_the_seed_finishes):
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    await fire_old_save_delay(hass)

    assert f"{DOMAIN}.{entry.entry_id}.{zone_id}.samples" not in hass_storage


async def test_startup_completing_during_unload_starts_no_seeding(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.set_state(CoreState.not_running)
    seed = AsyncMock(return_value=[])
    flush = ZoneRuntime.async_flush

    async def flush_while_ha_finishes_starting(self: ZoneRuntime) -> None:
        await flush(self)
        hass.set_state(CoreState.running)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        for _ in range(20):
            await asyncio.sleep(0)

    with patch.object(zone_module, "async_seed_samples", seed):
        entry = make_entry(hass, [zone_data()])
        coordinator = await setup(hass, entry)
        zone = zone_named(coordinator)
        with patch.object(ZoneRuntime, "async_flush", flush_while_ha_finishes_starting):
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert seed.await_count == 0
    assert zone.seeding is False
    assert not coordinator._seed_tasks


async def test_the_plan_is_given_the_stored_heat(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    seen: list[Any] = []
    real = zone_module.plan_zone

    def spy(inp: Any) -> Any:
        seen.append(inp)
        return real(inp)

    with patch.object(zone_module, "plan_zone", spy):
        entry = make_entry(hass, [zone_data()])
        store_zone(hass_storage, entry, "Main", shadow=False)
        coordinator = await setup(hass, entry)

    zone = zone_named(coordinator)
    assert seen[-1].mass == zone_module.stored_heat(zone.samples)

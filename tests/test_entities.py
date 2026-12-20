"""Tests for the entities and the diagnostics (entity.py and the platforms, Task 17)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, EntityCategory
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator

from custom_components.comfort_optimizer import coordinator as coordinator_module
from custom_components.comfort_optimizer import zone as zone_module
from custom_components.comfort_optimizer.const import (
    CONF_CLIMATE,
    CONF_DEHUM_RATED_W,
    CONF_NAME,
    CONF_UNIT,
    DOMAIN,
)
from custom_components.comfort_optimizer.coordinator import HomeCoordinator
from custom_components.comfort_optimizer.core.humidity import predict_rh
from custom_components.comfort_optimizer.core.types import (
    HumidityParams,
    Plan,
    PlanStep,
    Sample,
)
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from custom_components.comfort_optimizer.diagnostics import async_get_config_entry_diagnostics
from custom_components.comfort_optimizer.entity import plan_rows
from custom_components.comfort_optimizer.inputs import HORIZON_STEPS, dews_at
from custom_components.comfort_optimizer.store import _encode_humidity
from custom_components.comfort_optimizer.zone import ZoneStatus
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE,
    CLIMATE_2,
    DEHUM,
    HANDS_OFF,
    HUMIDITY,
    PARAMS,
    PRICE,
    WINDOW,
    World,
    make_entry,
    run_cycle,
    setup,
    store_zone,
    zone_data,
    zone_named,
)

ZONE = "Whole house"
HOME_ENTITIES = {
    # entity id: translation key (also the unique id suffix)
    "switch.comfort_optimizer_enabled": "enabled",
    "switch.comfort_optimizer_windows_open": "windows_open",
    "switch.comfort_optimizer_window_suggestions": "window_suggestions",
    "binary_sensor.comfort_optimizer_windows_favorable": "windows_favorable",
    "sensor.comfort_optimizer_cost_today": "cost_today",
    "sensor.comfort_optimizer_minutes_outside_today": "minutes_outside_today",
    "sensor.comfort_optimizer_minutes_outside_month": "minutes_outside_month",
    "number.comfort_optimizer_max_temperature": "max_temp",
    "number.comfort_optimizer_min_temperature_awake": "min_temp_awake",
    "number.comfort_optimizer_min_temperature_asleep": "min_temp_asleep",
    "number.comfort_optimizer_humidity_goal": "humidity_goal",
    "number.comfort_optimizer_away_max_temperature": "unocc_max_temp",
    "number.comfort_optimizer_away_min_temperature": "unocc_min_temp",
    "time.comfort_optimizer_sleep_start": "sleep_start",
    "time.comfort_optimizer_sleep_end": "sleep_end",
    "time.comfort_optimizer_quiet_start": "quiet_start",
    "time.comfort_optimizer_quiet_end": "quiet_end",
}
ZONE_ENTITIES = {
    "sensor.whole_house_status": "status",
    "sensor.whole_house_target_low": "target_low",
    "sensor.whole_house_target_high": "target_high",
    "sensor.whole_house_reason": "reason",
    "sensor.whole_house_model_error": "model_error",
    "sensor.whole_house_cost_today": "cost_today",
    "sensor.whole_house_minutes_outside_today": "minutes_outside_today",
    "sensor.whole_house_minutes_outside_month": "minutes_outside_month",
    "button.whole_house_resume": "resume",
    "button.whole_house_reset_learning": "reset_learning",
    "button.whole_house_re_learn_baseline": "relearn_baseline",
    "switch.whole_house_shadow_mode": "shadow_mode",
    "switch.whole_house_comfort_alerts": "comfort_alerts",
    "number.whole_house_max_temperature": "max_temp",
    "number.whole_house_min_temperature_awake": "min_temp_awake",
    "number.whole_house_min_temperature_asleep": "min_temp_asleep",
    "number.whole_house_humidity_goal": "humidity_goal",
    "number.whole_house_away_max_temperature": "unocc_max_temp",
    "number.whole_house_away_min_temperature": "unocc_min_temp",
    "time.whole_house_sleep_start": "sleep_start",
    "time.whole_house_sleep_end": "sleep_end",
    "button.whole_house_reset_to_home_values": "reset_overrides",
}
# Est. saved is unavailable until the zone has a baseline (see test_baseline_ha).
SAVED_ENTITIES = {
    "sensor.comfort_optimizer_est_saved": "home",
    "sensor.whole_house_est_saved": "zone",
}
STATUS = "sensor.whole_house_status"
SHADOW = "switch.whole_house_shadow_mode"
ENABLED = "switch.comfort_optimizer_enabled"
WINDOWS_OPEN = "switch.comfort_optimizer_windows_open"
PLAN_KEYS = {"t", "low", "high", "t_pred", "rh_pred", "price"}
HPARAMS = HumidityParams(k_out=0.05, k_cool=-2.0, k_dehum=-4.0, rmse=1.5, n_samples=500)


@pytest.fixture(autouse=True)
async def home_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("America/New_York")
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(AFTERNOON)


@pytest.fixture
def world(hass: HomeAssistant) -> World:
    hass.states.async_set(HANDS_OFF, "off")
    return World(hass)


def whole_house(**changes: Any) -> dict[str, Any]:
    return zone_data(ZONE, **changes)


async def setup_home(
    hass: HomeAssistant,
    hass_storage: dict,
    *,
    stored: dict[str, Any] | None = None,
    hparams: HumidityParams | None = None,
    unit: str = UNIT_F,
    zone: dict[str, Any] | None = None,
    **options: Any,
) -> tuple[MockConfigEntry, HomeCoordinator]:
    entry = make_entry(hass, [whole_house(**(zone or {}))], **options)
    if unit != UNIT_F:
        hass.config_entries.async_update_entry(entry, data={CONF_UNIT: unit})
    if stored is not None or hparams is not None:
        store_zone(hass_storage, entry, ZONE, **(stored or {}))
    if hparams is not None:
        zone_id = next(iter(entry.subentries))
        key = f"{DOMAIN}.{entry.entry_id}.{zone_id}"
        hass_storage[key]["data"]["humidity"] = _encode_humidity(hparams)
    coordinator = await setup(hass, entry)
    return entry, coordinator


def state_of(hass: HomeAssistant, entity_id: str) -> State:
    state = hass.states.get(entity_id)
    assert state is not None, entity_id
    return state


async def call(hass: HomeAssistant, domain: str, service: str, entity_id: str) -> None:
    await hass.services.async_call(
        domain, service, {ATTR_ENTITY_ID: entity_id}, blocking=True
    )
    await hass.async_block_till_done()


# --- existence, ids and devices ---


async def test_entities_exist_with_their_ids_and_devices(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_home(hass, hass_storage)
    zone_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    devices = dr.async_get(hass)

    home = devices.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert home is not None
    assert home.name == "Comfort Optimizer"
    zone_device = devices.async_get_device_by_identifier(
        (DOMAIN, f"{entry.entry_id}_{zone_id}"), entry.entry_id
    )
    assert zone_device is not None
    assert zone_device.name == ZONE
    assert zone_device.via_device_id == home.id
    assert home.entry_type is dr.DeviceEntryType.SERVICE
    assert zone_device.entry_type is dr.DeviceEntryType.SERVICE

    for entity_id, key in HOME_ENTITIES.items():
        reg = registry.async_get(entity_id)
        assert reg is not None, entity_id
        assert reg.unique_id == f"{entry.entry_id}_home_{key}"
        assert reg.translation_key == key
        assert reg.device_id == home.id
        assert reg.config_subentry_id is None
        assert state_of(hass, entity_id).state != STATE_UNAVAILABLE
    for entity_id in SAVED_ENTITIES:
        assert state_of(hass, entity_id).state == STATE_UNAVAILABLE
    for entity_id, key in ZONE_ENTITIES.items():
        reg = registry.async_get(entity_id)
        assert reg is not None, entity_id
        assert reg.unique_id == f"{entry.entry_id}_{zone_id}_{key}"
        assert reg.translation_key == key
        assert reg.device_id == zone_device.id
        assert reg.config_subentry_id == zone_id
        assert state_of(hass, entity_id).state != STATE_UNAVAILABLE
    assert len(er.async_entries_for_config_entry(registry, entry.entry_id)) == len(
        HOME_ENTITIES
    ) + len(ZONE_ENTITIES) + len(SAVED_ENTITIES)


async def test_new_zone_shadow_switch_is_on_and_toggles(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_home(hass, hass_storage)
    zone = zone_named(coordinator, ZONE)

    assert state_of(hass, SHADOW).state == "on"
    await call(hass, "switch", "turn_off", SHADOW)
    assert zone.shadow is False
    assert state_of(hass, SHADOW).state == "off"
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"]["data"]["state"]
    assert stored["shadow"] is False
    await call(hass, "switch", "turn_on", SHADOW)
    assert zone.shadow is True
    assert state_of(hass, SHADOW).state == "on"


async def test_climate_swap_keeps_the_ids_and_shows_learning_until_refit(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    entry, coordinator = await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    registry = er.async_get(hass)
    before = {e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(
        registry, entry.entry_id
    )}
    assert state_of(hass, STATUS).state == "shadow"

    subentry = next(iter(entry.subentries.values()))
    hass.config_entries.async_update_subentry(
        entry, subentry, data={**subentry.data, CONF_CLIMATE: CLIMATE_2}
    )
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    assert zone_named(coordinator, ZONE).climate_id == CLIMATE_2
    after = {e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(
        registry, entry.entry_id
    )}
    assert after == before
    assert state_of(hass, STATUS).state == "learning"
    await run_cycle(hass, freezer, coordinator)
    assert state_of(hass, STATUS).state == "learning"

    # The next successful refit ends it.
    with patch.object(zone_module, "fit_thermal", return_value=PARAMS):
        target = datetime(2026, 7, 16, 3, 30, tzinfo=AFTERNOON.tzinfo)
        freezer.move_to(target)
        await coordinator._async_refit(target)
    await run_cycle(hass, freezer, coordinator)
    assert state_of(hass, STATUS).state == "shadow"


# --- the status sensor ---


async def test_status_sensor_states_and_attributes(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    zone = zone_named(coordinator, ZONE)
    state = state_of(hass, STATUS)

    assert state.state == ZoneStatus.SHADOW.value
    assert state.attributes["device_class"] == SensorDeviceClass.ENUM
    assert state.attributes["options"] == [s.value for s in ZoneStatus]
    assert state.attributes["pause_until"] is None
    assert state.attributes["occupied"] is True
    assert state.attributes["comfort_at_risk"] is False
    assert state.attributes["last_error"] is None
    assert state.attributes["unit"] == "F"

    plan = state.attributes["plan"]
    assert zone.plan is not None
    assert 0 < len(plan) <= 144
    assert len(plan) == min(HORIZON_STEPS, 144)
    for row, step in zip(plan, zone.plan.steps, strict=False):
        assert set(row) == PLAN_KEYS
        assert row["t"] == dt_util.as_local(step.t).isoformat()
        for key in ("low", "high", "t_pred"):
            assert row[key] == round(getattr(step, key), 1)
        assert row["rh_pred"] is None  # no RH reading and no humidity model
        assert row["price"] == 0.15  # the flat price (prices keep 3 decimals)
    assert plan[0]["t"].endswith("-04:00")  # local time

    # The plan is not recorded.
    assert "plan" in state.state_info["unrecorded_attributes"]


async def test_status_shows_a_manual_pause(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    until = dt_util.utcnow() + timedelta(hours=2)
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={
            "params": PARAMS,
            "model_climate": CLIMATE,
            "shadow": False,
            "pause_until": until.isoformat(),
        },
    )
    state = state_of(hass, STATUS)
    assert state.state == "paused_manual"
    assert state.attributes["pause_until"] == dt_util.as_local(until).isoformat()

    await call(hass, "button", "press", "button.whole_house_resume")
    zone = zone_named(coordinator, ZONE)
    assert zone.pause_until is None
    await run_cycle(hass, freezer, coordinator)
    state = state_of(hass, STATUS)
    assert state.state == "active"
    assert state.attributes["pause_until"] is None


# --- the other zone sensors and the buttons ---


async def test_target_reason_and_model_error_sensors(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None and zone.band is not None
    registry = er.async_get(hass)

    for entity_id, value in (
        ("sensor.whole_house_target_low", zone.band[0]),
        ("sensor.whole_house_target_high", zone.band[1]),
    ):
        state = state_of(hass, entity_id)
        assert float(state.state) == pytest.approx(value)
        assert state.attributes["device_class"] == SensorDeviceClass.TEMPERATURE
        assert state.attributes["unit_of_measurement"] == UNIT_F
        reg = registry.async_get(entity_id)
        assert reg is not None
        assert reg.options["sensor"]["suggested_display_precision"] == 1

    assert state_of(hass, "sensor.whole_house_reason").state == zone.plan.reason

    error = state_of(hass, "sensor.whole_house_model_error")
    assert float(error.state) == pytest.approx(0.3)
    assert error.attributes["device_class"] == SensorDeviceClass.TEMPERATURE_DELTA
    assert error.attributes["unit_of_measurement"] == UNIT_F
    assert error.attributes["state_class"] == SensorStateClass.MEASUREMENT
    reg = registry.async_get("sensor.whole_house_model_error")
    assert reg is not None
    assert reg.entity_category is EntityCategory.DIAGNOSTIC
    assert reg.options["sensor"]["suggested_display_precision"] == 2


async def test_no_plan_and_no_model_read_unknown(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_remove(CLIMATE)  # no reading: no plan
    await setup_home(hass, hass_storage)
    for entity_id in (
        "sensor.whole_house_target_low",
        "sensor.whole_house_target_high",
        "sensor.whole_house_reason",
        "sensor.whole_house_model_error",
    ):
        assert state_of(hass, entity_id).state == "unknown"
    assert state_of(hass, STATUS).attributes["plan"] == []


async def test_reset_learning_button(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    zone = zone_named(coordinator, ZONE)

    await call(hass, "button", "press", "button.whole_house_reset_learning")

    assert zone.params is None
    assert state_of(hass, STATUS).state == "learning"
    assert state_of(hass, "sensor.whole_house_model_error").state == "unknown"


# --- the home entities ---


async def test_zone_cost_sensor_state(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)
    _, coordinator = await setup_home(hass, hass_storage, stored={"shadow": False})
    zone = next(iter(coordinator.zones.values()))
    coordinator.monitor.add_cost(2.0, 0.25, zone.zone_id, dehum_kwh=1.0)
    coordinator.async_update_listeners()

    state = state_of(hass, "sensor.whole_house_cost_today")
    assert float(state.state) == pytest.approx(2.0 * 0.25 + 1.0 * 0.25)
    assert state.attributes["device_class"] == SensorDeviceClass.MONETARY
    assert state.attributes["unit_of_measurement"] == hass.config.currency
    assert state.attributes["state_class"] == SensorStateClass.TOTAL
    assert state.attributes["last_reset"] == dt_util.start_of_local_day().isoformat()
    assert coordinator.cost_today == pytest.approx(float(state.state))


async def test_cost_and_minutes_sensors(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)
    _, coordinator = await setup_home(hass, hass_storage, stored={"shadow": False})
    coordinator.monitor.add_cost(2.0, 0.25)
    await run_cycle(hass, freezer, coordinator)
    await run_cycle(hass, freezer, coordinator)
    midnight = dt_util.start_of_local_day()
    first = dt_util.start_of_local_day(dt_util.now().date().replace(day=1))

    cost = state_of(hass, "sensor.comfort_optimizer_cost_today")
    assert float(cost.state) == pytest.approx(coordinator.cost_today)
    assert coordinator.cost_today >= 0.5
    assert cost.attributes["device_class"] == SensorDeviceClass.MONETARY
    assert cost.attributes["unit_of_measurement"] == hass.config.currency
    assert cost.attributes["state_class"] == SensorStateClass.TOTAL
    assert cost.attributes["last_reset"] == midnight.isoformat()
    reg = er.async_get(hass).async_get("sensor.comfort_optimizer_cost_today")
    assert reg is not None
    assert reg.options["sensor"]["suggested_display_precision"] == 2

    for prefix in ("comfort_optimizer", "whole_house"):
        for period, reset in (("today", midnight), ("month", first)):
            state = state_of(hass, f"sensor.{prefix}_minutes_outside_{period}")
            assert state.state == "30", state.entity_id
            assert state.attributes["device_class"] == SensorDeviceClass.DURATION
            assert state.attributes["unit_of_measurement"] == "min"
            assert state.attributes["state_class"] == SensorStateClass.TOTAL
            assert state.attributes["last_reset"] == reset.isoformat()


async def test_windows_favorable_binary_sensor(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(hass, hass_storage)
    with patch.object(
        coordinator_module, "open_favorable", return_value=(True, "cooler air")
    ):
        await run_cycle(hass, freezer, coordinator)
    state = state_of(hass, "binary_sensor.comfort_optimizer_windows_favorable")
    assert state.state == "on"
    assert state.attributes["reason"] == "cooler air"

    with patch.object(
        coordinator_module, "open_favorable", return_value=(False, "")
    ):
        await run_cycle(hass, freezer, coordinator)
    assert state_of(hass, "binary_sensor.comfort_optimizer_windows_favorable").state == "off"


async def test_enabled_switch_round_trips_through_the_store(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_home(hass, hass_storage)
    assert state_of(hass, ENABLED).state == "on"

    await call(hass, "switch", "turn_off", ENABLED)
    assert coordinator.enabled is False
    assert state_of(hass, ENABLED).state == "off"
    assert hass_storage[f"{DOMAIN}.{entry.entry_id}.home"]["data"]["enabled"] is False

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.enabled is False
    assert state_of(hass, ENABLED).state == "off"

    await call(hass, "switch", "turn_on", ENABLED)
    assert entry.runtime_data.enabled is True
    assert state_of(hass, ENABLED).state == "on"


async def test_windows_open_switch_in_button_mode(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(hass, hass_storage)
    assert state_of(hass, WINDOWS_OPEN).state == "off"

    await call(hass, "switch", "turn_on", WINDOWS_OPEN)
    assert coordinator.windows.state == "open"
    assert state_of(hass, WINDOWS_OPEN).state == "on"

    await call(hass, "switch", "turn_off", WINDOWS_OPEN)
    assert coordinator.windows.state == "closed"
    assert state_of(hass, WINDOWS_OPEN).state == "off"


async def test_windows_open_switch_in_sensors_mode_raises(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(WINDOW, "off")
    _, coordinator = await setup_home(hass, hass_storage, home_window_sensors=[WINDOW])
    assert coordinator.sensors_mode

    for service in ("turn_on", "turn_off"):
        with pytest.raises(ServiceValidationError) as err:
            await call(hass, "switch", service, WINDOWS_OPEN)
        assert err.value.translation_domain == DOMAIN
        assert err.value.translation_key == "windows_from_sensors"
        assert str(err.value) == "The window state comes from the window sensors in this home"
    assert coordinator.windows.state == "closed"


# --- availability ---


async def test_zone_missing_during_a_reload_is_unavailable(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(hass, hass_storage)
    zone = zone_named(coordinator, ZONE)

    coordinator.zones.pop(zone.zone_id)
    try:
        coordinator.async_update_listeners()
        await hass.async_block_till_done()
        for entity_id in ZONE_ENTITIES:
            assert state_of(hass, entity_id).state == STATE_UNAVAILABLE, entity_id
        for entity_id in HOME_ENTITIES:
            assert state_of(hass, entity_id).state != STATE_UNAVAILABLE, entity_id
    finally:
        coordinator.zones[zone.zone_id] = zone
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert state_of(hass, STATUS).state != STATE_UNAVAILABLE


async def test_a_failed_cycle_keeps_the_controls_available(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(hass, hass_storage)
    with patch.object(coordinator, "_async_cycle", side_effect=RuntimeError("test failure")):
        await run_cycle(hass, freezer, coordinator)
    assert not coordinator.last_update_success

    for entity_id in (ENABLED, WINDOWS_OPEN, SHADOW, "button.whole_house_resume"):
        assert state_of(hass, entity_id).state != STATE_UNAVAILABLE, entity_id
    assert state_of(hass, STATUS).state == STATE_UNAVAILABLE
    await call(hass, "switch", "turn_off", ENABLED)
    assert coordinator.enabled is False


# --- diagnostics ---


async def test_diagnostics_redact_people_and_notify_targets(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    world: World,
    hass_storage: dict,
) -> None:
    world.climate(current_humidity=58)
    entry, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        hparams=HPARAMS,
        people=["person.test_a"],
        notify_services=["notify.test_phone_one"],
        notify_script="script.test_notify",
    )
    zone = zone_named(coordinator, ZONE)

    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)

    text = str(diag)
    for secret in ("person.test_a", "notify.test_phone_one", "script.test_notify"):
        assert secret not in text
    options = diag["entry"]["options"]
    for key in ("people", "notify_services", "notify_script"):
        assert options[key] == "**REDACTED**"
    assert diag["entry"]["data"] == {"unit": UNIT_F}
    (sub,) = diag["entry"]["subentries"].values()
    assert sub["data"][CONF_CLIMATE] == CLIMATE

    zone_diag = diag["zones"][zone.zone_id]
    assert zone_diag["name"] == ZONE
    assert zone_diag["status"] == "shadow"
    assert zone_diag["last_error"] is None
    assert zone_diag["shadow"] is True
    assert zone_diag["pause_until"] is None
    assert zone_diag["params"]["rmse"] == 0.3
    assert zone_diag["params"]["fitted_at"] == PARAMS.fitted_at.isoformat()
    assert zone_diag["hparams"] == {
        "k_out": 0.05,
        "k_cool": -2.0,
        "k_dehum": -4.0,
        "rmse": 1.5,
        "n_samples": 500,
    }
    assert len(zone_diag["plan"]["steps"]) == len(state_of(hass, STATUS).attributes["plan"])
    assert zone_diag["plan"]["reason"] == zone.plan.reason
    steps = zone_diag["plan"]["steps"]
    assert steps[0]["rh_pred"] == 58.0
    assert all(isinstance(row["rh_pred"], float) for row in steps)
    assert diag["windows"]["state"] == "closed"
    assert diag["prev_modes"] == {}
    assert diag["monitor"] == coordinator.monitor.to_dict()


async def test_removing_the_zone_removes_its_entities_and_device(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, _ = await setup_home(hass, hass_storage)
    zone_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    identifier = (DOMAIN, f"{entry.entry_id}_{zone_id}")
    assert devices.async_get_device_by_identifier(identifier, entry.entry_id) is not None

    assert hass.config_entries.async_remove_subentry(entry, zone_id)
    await hass.async_block_till_done()

    assert devices.async_get_device_by_identifier(identifier, entry.entry_id) is None
    remaining = {e.entity_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)}
    assert remaining == set(HOME_ENTITIES) | {"sensor.comfort_optimizer_est_saved"}
    for entity_id in ZONE_ENTITIES:
        assert hass.states.get(entity_id) is None
    assert devices.async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)


# --- predicted RH (fix round 1) ---


async def test_rh_pred_is_rolled_forward_with_a_humidity_model(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.climate(current_humidity=58)
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        hparams=HPARAMS,
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None
    steps = zone.plan.steps
    dews = dews_at(coordinator.forecast, [s.t for s in steps])
    assert dews[0] is not None  # the outdoor term is in

    expected: list[float] = []
    rh = 58.0
    for k, step in enumerate(steps):
        expected.append(rh)
        # The interval mean, as the humidity model is fitted; the last step alone.
        t_mean = (step.t_pred + steps[k + 1].t_pred) / 2 if k + 1 < len(steps) else step.t_pred
        rh = predict_rh(HPARAMS, rh, t_mean, dews[k], step.e_cool, 0.0, zone.unit)

    assert zone.rh_pred == expected
    assert len(set(expected)) > 1  # a real prediction, not a flat line
    rows = state_of(hass, STATUS).attributes["plan"]
    assert [row["rh_pred"] for row in rows] == [round(v, 1) for v in expected[:144]]


@pytest.mark.parametrize(
    ("humidity", "hparams"),
    [(None, HPARAMS), (58, None)],
    ids=["no-rh-reading", "no-humidity-model"],
)
async def test_rh_pred_is_none_without_a_reading_or_a_model(
    hass: HomeAssistant,
    world: World,
    hass_storage: dict,
    humidity: float | None,
    hparams: HumidityParams | None,
) -> None:
    if humidity is not None:
        world.climate(current_humidity=humidity)
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        hparams=hparams,
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None
    assert zone.rh_pred == [None] * len(zone.plan.steps)
    rows = state_of(hass, STATUS).attributes["plan"]
    assert {row["rh_pred"] for row in rows} == {None}


async def test_rh_pred_stops_at_a_bad_input_and_the_dehumidifier_counts_at_step_0(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.climate(current_humidity=58)
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        hparams=HPARAMS,
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None
    dews: list[float | None] = [None] * len(zone.plan.steps)

    # A non-finite planned temperature at step 2: step 1's interval mean uses
    # it, so steps 0-1 are predicted and the rest None.
    steps = list(zone.plan.steps)
    steps[2] = replace(steps[2], t_pred=float("nan"))
    bad = replace(zone.plan, steps=steps)
    out = zone._predict_rh(bad, dews, dehum_on=False)
    assert all(v is not None for v in out[:2])
    assert out[2:] == [None] * (len(steps) - 2)

    # A running dehumidifier: its rated energy for step 0 only.
    zone.cfg = {**zone.cfg, CONF_DEHUM_RATED_W: 500}
    assert zone._dehum_step_kwh() == pytest.approx(0.125)
    out = zone._predict_rh(zone.plan, dews, dehum_on=True)
    first, second, third = zone.plan.steps[:3]
    t_first = (first.t_pred + second.t_pred) / 2
    assert out[1] == predict_rh(HPARAMS, 58.0, t_first, None, first.e_cool, 0.125, zone.unit)
    t_second = (second.t_pred + third.t_pred) / 2
    assert out[2] == predict_rh(HPARAMS, out[1], t_second, None, second.e_cool, 0.0, zone.unit)
    # The last step has no next state: its own temperature.
    last = zone.plan.steps[-1]
    out_last = predict_rh(HPARAMS, out[-1], last.t_pred, None, last.e_cool, 0.0, zone.unit)
    longer = zone._predict_rh(
        replace(zone.plan, steps=[*zone.plan.steps, last]), [*dews, None], dehum_on=True
    )
    assert longer[-1] == out_last
    # Not running: no dehumidifier energy at all.
    out = zone._predict_rh(zone.plan, dews, dehum_on=False)
    assert out[1] == predict_rh(HPARAMS, 58.0, t_first, None, first.e_cool, 0.0, zone.unit)

    # Without rated watts: the 90th percentile of the sampled steps it ran in
    # (a full step; partly-run steps would pull a mean down).
    zone.cfg = {**zone.cfg, CONF_DEHUM_RATED_W: None}
    base = Sample(dt_util.utcnow(), 75.0, 90.0, 0.0, 0.0, 55.0, 60.0, 0.0, None)
    zone.samples = [base] + [replace(base, e_dehum=e) for e in (0.1, 0.2, 0.3, 0.4, 0.5)]
    assert zone._dehum_step_kwh() == pytest.approx(0.46)
    zone.samples = [base, replace(base, e_dehum=0.2)]
    assert zone._dehum_step_kwh() == pytest.approx(0.2)
    zone.samples = [base]
    assert zone._dehum_step_kwh() == 0.0


@pytest.mark.parametrize("shadow", [False, True], ids=["in-control", "shadow"])
async def test_rh_pred_follows_the_dehumidifier_that_open_windows_turn_off(
    hass: HomeAssistant, world: World, hass_storage: dict, shadow: bool
) -> None:
    # RH 62 is more than 5 above the 55 goal: the plan runs the dehumidifier.
    hass.states.async_set(HUMIDITY, "62", {"unit_of_measurement": "%"})
    hass.states.async_set(DEHUM, "on", {"humidity": 50, "min_humidity": 30, "max_humidity": 80})
    hass.states.async_set(WINDOW, "on")
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE, "shadow": shadow},
        hparams=HPARAMS,
        zone={"humidity_sensors": [HUMIDITY], "dehumidifier": DEHUM, CONF_DEHUM_RATED_W: 500},
        home_window_sensors=[WINDOW],
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    assert zone.plan is not None
    assert zone._run_dehum is True  # the plan's decision
    steps = zone.plan.steps
    dews = dews_at(coordinator.forecast, [s.t for s in steps])
    t_mean = (steps[0].t_pred + steps[1].t_pred) / 2

    # In control the windows turn it off, so step 0 has no dehumidifier
    # energy; shadow makes no device call and keeps the plan's decision.
    e_dehum = 0.125 if shadow else 0.0
    assert zone.rh_pred[1] == predict_rh(
        HPARAMS, 62.0, t_mean, dews[0], steps[0].e_cool, e_dehum, zone.unit
    )
    assert world.device_calls(DEHUM) == ([] if shadow else ["humidifier.turn_off"])


# --- plan rows (M1) ---


def _plan(n: int, **step: float) -> Plan:
    start = datetime(2026, 7, 15, 20, 0, tzinfo=UTC)
    values = {"low": 70.04, "high": 77.96, "t_pred": 74.25, "price": 0.15345} | step
    steps = [
        PlanStep(
            t=start + k * timedelta(minutes=15),
            low=values["low"],
            high=values["high"],
            t_pred=values["t_pred"],
            price=values["price"],
            e_cool=0.0,
            e_heat=0.0,
        )
        for k in range(n)
    ]
    return Plan(steps, 70.0, 78.0, "heat_cool", "test", 0.0, True, 0.5)


async def test_plan_rows_cap_rounding_and_non_finite(hass: HomeAssistant) -> None:
    rows = plan_rows(_plan(150), [50.04] * 150)
    assert len(rows) == 144
    assert rows[0] == {
        "t": "2026-07-15T16:00:00-04:00",
        "low": 70.0,
        "high": 78.0,
        "t_pred": 74.2,
        "rh_pred": 50.0,
        "price": 0.153,
    }
    assert plan_rows(None) == []
    # Shorter rh_pred, NaN or inf anywhere: None.
    rows = plan_rows(
        _plan(3, low=float("nan"), high=float("inf"), t_pred=float("-inf"), price=float("nan")),
        [float("nan")],
    )
    for row in rows:
        assert [row[k] for k in ("low", "high", "t_pred", "rh_pred", "price")] == [None] * 5


# --- units (M3) ---


# The test thermal model in C: PARAMS's per-step gain and coefficients scaled
# by 5/9 (a degree C is 1.8 degrees F), so the plan is the F plan in C.
PARAMS_C = replace(PARAMS, g=0.028, c_cool=-0.556, c_heat=0.556, rmse=0.17)
# Comfort options in C (about the F defaults: 70/67-78 F, setback 64-82 F).
OPTIONS_C = {
    "max_temp": 26.0,
    "min_temp_awake": 21.0,
    "min_temp_asleep": 19.5,
    "unocc_max_temp": 28.0,
    "unocc_min_temp": 18.0,
    "precondition_limit": 23.5,
    "dehum_cool_floor": 23.5,
    "dehum_max_overcool": 1.0,
}
CLIMATE_C = {
    "current_temperature": 24,
    "target_temp_low": 20,
    "target_temp_high": 26,
    "min_temp": 10,
    "max_temp": 32,
}


@pytest.mark.parametrize(
    ("unit", "letter", "climate", "params", "options", "zone", "plausible"),
    [
        (UNIT_F, "F", {}, PARAMS, {}, {}, (60.0, 95.0)),
        (UNIT_C, "C", CLIMATE_C, PARAMS_C, OPTIONS_C, {"min_gap": 1.0}, (15.0, 35.0)),
    ],
    ids=["fahrenheit", "celsius"],
)
async def test_sensor_units_follow_the_home_unit(
    hass: HomeAssistant,
    world: World,
    hass_storage: dict,
    unit: str,
    letter: str,
    climate: dict[str, Any],
    params: Any,
    options: dict[str, Any],
    zone: dict[str, Any],
    plausible: tuple[float, float],
) -> None:
    if unit == UNIT_C:
        hass.config.units = METRIC_SYSTEM
    world.climate(**climate)
    _, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": params, "model_climate": CLIMATE},
        unit=unit,
        zone=zone,
        **options,
    )
    runtime = zone_named(coordinator, ZONE)
    assert runtime.band is not None
    assert runtime.unit == unit

    for entity_id in ("sensor.whole_house_target_low", "sensor.whole_house_target_high"):
        assert state_of(hass, entity_id).attributes["unit_of_measurement"] == unit
    assert float(state_of(hass, "sensor.whole_house_target_low").state) == pytest.approx(
        runtime.band[0]
    )
    error = state_of(hass, "sensor.whole_house_model_error")
    assert error.attributes["unit_of_measurement"] == unit
    assert float(error.state) == pytest.approx(params.rmse)
    assert state_of(hass, STATUS).attributes["unit"] == letter

    # Physically plausible in the home unit: the band inside the limits now,
    # every step's limits the configured ones, every prediction a room temperature.
    limits = runtime.limits_now
    assert limits.min_temp <= runtime.band[0] < runtime.band[1] <= limits.max_temp
    plan = runtime.plan
    assert plan is not None and plan.feasible
    settings = runtime.settings
    lows = {settings.min_temp_awake, settings.min_temp_asleep}
    for step in plan.steps:
        assert step.low in lows and step.high == settings.max_temp
        assert plausible[0] <= step.t_pred <= plausible[1]
        assert step.low - plan.margin <= step.t_pred <= step.high + plan.margin
    if unit == UNIT_C:
        assert (settings.max_temp, settings.min_temp_awake) == (26.0, 21.0)


# --- diagnostics without a loaded entry, the reason cut (M7) ---


async def test_diagnostics_of_an_entry_not_loaded(hass: HomeAssistant) -> None:
    entry = make_entry(
        hass,
        [whole_house()],
        people=["person.test_a"],
        notify_services=["notify.test_phone_one"],
        notify_script="script.test_notify",
    )

    diag = await async_get_config_entry_diagnostics(hass, entry)

    assert set(diag) == {"entry"}
    for key in ("people", "notify_services", "notify_script"):
        assert diag["entry"]["options"][key] == "**REDACTED**"
    (sub,) = diag["entry"]["subentries"].values()
    assert sub["title"] == ZONE


async def test_reason_state_is_cut_to_255_characters(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_home(hass, hass_storage)
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None

    zone.plan = replace(zone.plan, reason="x" * 300)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert state_of(hass, "sensor.whole_house_reason").state == "x" * 255


# --- zone rename ---


async def test_renaming_the_zone_renames_its_device_and_keeps_the_entity_ids(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, _ = await setup_home(hass, hass_storage)
    zone_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    before = {
        e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }

    subentry = entry.subentries[zone_id]
    hass.config_entries.async_update_subentry(
        entry, subentry, title="Downstairs", data={**subentry.data, CONF_NAME: "Downstairs"}
    )
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, f"{entry.entry_id}_{zone_id}"), entry.entry_id
    )
    assert device is not None
    assert device.name == "Downstairs"
    after = {
        e.entity_id: e.unique_id for e in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    assert after == before
    assert zone_named(entry.runtime_data, "Downstairs").zone_id == zone_id
    assert state_of(hass, STATUS).state != STATE_UNAVAILABLE


# --- the price fallback is shown (final review I1) ---

REASON = "sensor.whole_house_reason"
COST = "sensor.comfort_optimizer_cost_today"


def hourly_prices(hours: int = 40) -> list[dict[str, Any]]:
    start = dt_util.now().replace(minute=0, second=0, microsecond=0)
    return [
        {"start": (start + timedelta(hours=h)).isoformat(), "price": 0.2} for h in range(hours)
    ]


async def test_price_fallback_is_shown_on_the_sensors_and_in_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
) -> None:
    hass.states.async_set(PRICE, "0.2")  # no forecast: later steps borrow a price
    entry, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        price_mode="sensor",
        price_sensor=PRICE,
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None

    assert coordinator.price_fallback is True
    assert state_of(hass, COST).attributes["price_fallback"] is True
    assert state_of(hass, STATUS).attributes["price_fallback"] is True
    assert state_of(hass, REASON).state == f"{zone.plan.reason} (prices estimated)"
    assert state_of(hass, REASON).state.isascii()
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["price_fallback"] is True

    # Prices for the whole horizon return.
    hass.states.async_set(PRICE, "0.2", {"forecast": hourly_prices()})
    await run_cycle(hass, freezer, coordinator)

    assert coordinator.price_fallback is False
    assert state_of(hass, COST).attributes["price_fallback"] is False
    assert state_of(hass, STATUS).attributes["price_fallback"] is False
    assert state_of(hass, REASON).state == zone.plan.reason
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert diag["price_fallback"] is False


def day_prices(days_ahead: int) -> list[dict[str, Any]]:
    """Hourly {time, price} items for one local day, `days_ahead` from today."""
    midnight = dt_util.start_of_local_day() + timedelta(days=days_ahead)
    return [
        {"time": (midnight + timedelta(hours=h)).isoformat(), "price": 0.2} for h in range(24)
    ]


async def test_steps_past_published_tomorrow_are_not_flagged(
    hass: HomeAssistant,
    hass_storage: dict,
    freezer: FrozenDateTimeFactory,
    world: World,
) -> None:
    # At 16:00 the 36 h plan runs to 04:00 the day after tomorrow: past what a
    # today-and-tomorrow source ever publishes. That tail is estimated, but
    # nothing is missing, so it is not reported.
    hass.states.async_set(
        PRICE, "0.2", {"prices_today": day_prices(0), "prices_tomorrow": day_prices(1)}
    )
    _entry, coordinator = await setup_home(
        hass,
        hass_storage,
        stored={"params": PARAMS, "model_climate": CLIMATE},
        price_mode="sensor",
        price_sensor=PRICE,
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None
    horizon_end = dt_util.now() + HORIZON_STEPS * timedelta(minutes=15)
    assert horizon_end > dt_util.start_of_local_day() + timedelta(days=2)
    assert coordinator.price_fallback is False
    assert state_of(hass, REASON).state == zone.plan.reason

    # Tomorrow's prices go missing: reported.
    hass.states.async_set(PRICE, "0.2", {"prices_today": day_prices(0)})
    await run_cycle(hass, freezer, coordinator)
    assert coordinator.price_fallback is True
    assert state_of(hass, REASON).state == f"{zone.plan.reason} (prices estimated)"


async def test_reason_cut_keeps_the_prices_estimated_note(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(PRICE, "0.2")
    _, coordinator = await setup_home(
        hass, hass_storage, price_mode="sensor", price_sensor=PRICE
    )
    zone = zone_named(coordinator, ZONE)
    assert zone.plan is not None

    zone.plan = replace(zone.plan, reason="x" * 300)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    state = state_of(hass, REASON).state
    assert len(state) == 255
    assert state.endswith("x (prices estimated)")


# --- final review M6: recent plan history in diagnostics ---


async def test_diagnostics_hold_the_last_8_plans_in_memory_only(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
) -> None:
    entry, coordinator = await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    zone = zone_named(coordinator, ZONE)
    for _ in range(9):  # 10 plans in all
        await run_cycle(hass, freezer, coordinator)

    # Called directly: the frozen clock has moved past the test client's token.
    diag = await async_get_config_entry_diagnostics(hass, entry)
    history = diag["zones"][zone.zone_id]["plan_history"]
    assert len(history) == 8
    assert all(
        set(row) == {"t", "mode", "low", "high", "reason", "feasible"} for row in history
    )
    assert zone.plan is not None
    assert history[-1] == {
        "t": dt_util.utcnow().isoformat(),
        "mode": zone.plan.hvac_mode,
        "low": zone.plan.low,
        "high": zone.plan.high,
        "reason": zone.plan.reason,
        "feasible": zone.plan.feasible,
    }
    times = [datetime.fromisoformat(row["t"]) for row in history]
    assert times == sorted(times)
    assert times[0] == dt_util.utcnow() - timedelta(minutes=15 * 7)
    assert "plan_history" not in str(hass_storage)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert len(diag["zones"][zone.zone_id]["plan_history"]) == 1  # the reload's first cycle


async def test_model_error_sensor_says_whether_stored_heat_is_used(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    await setup_home(
        hass, hass_storage, stored={"params": PARAMS, "model_climate": CLIMATE}
    )
    error = state_of(hass, "sensor.whole_house_model_error")
    assert error.attributes["stored_heat_used"] is False
    assert error.attributes["simple_model_error"] is None

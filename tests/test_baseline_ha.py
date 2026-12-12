"""Tests for the historical-setpoint baseline and the Est. saved sensors (baseline.py, zone.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.comfort_optimizer import zone as zone_module
from custom_components.comfort_optimizer.baseline import (
    BASELINE_DAYS,
    Baselines,
    async_derive_baselines,
)
from custom_components.comfort_optimizer.const import (
    CONF_CLIMATE,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_UNIT,
    DOMAIN,
)
from custom_components.comfort_optimizer.core.baseline import (
    BaselineSchedule,
    DehumSchedule,
    baseline_step,
)
from custom_components.comfort_optimizer.core.types import ComfortSettings, HumidityParams
from custom_components.comfort_optimizer.core.validation import UNIT_F
from custom_components.comfort_optimizer.monitor import ComfortMonitor
from custom_components.comfort_optimizer.store import _encode_humidity
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE,
    DEHUM,
    HANDS_OFF,
    PARAMS,
    TZ,
    World,
    make_entry,
    run_cycle,
    setup,
    store_zone,
    zone_data,
    zone_named,
)

HPARAMS = HumidityParams(k_out=0.05, k_cool=-2.0, k_dehum=-4.0, rmse=1.5, n_samples=500)
SHADOW = "switch.main_shadow_mode"
SAVED_ZONE = "sensor.main_est_saved"
SAVED_HOME = "sensor.comfort_optimizer_est_saved"
RELEARN = "button.main_re_learn_baseline"
CELLS = [(weekend, hour) for weekend in (False, True) for hour in range(24)]


def schedule(cool: float = 70.0, heat: float = 60.0, **changes: Any) -> BaselineSchedule:
    """A flat schedule: cool and heat setpoints everywhere."""
    values: dict[str, Any] = {
        "cool": dict.fromkeys(CELLS, cool),
        "heat": dict.fromkeys(CELLS, heat),
        "cool_fallback": False,
        "heat_fallback": False,
        "source_start": datetime(2026, 6, 17, tzinfo=UTC),
        "source_end": datetime(2026, 7, 15, tzinfo=UTC),
    }
    values.update(changes)
    return BaselineSchedule(**values)


def dehum_schedule(target: float = 40.0, on: bool = True) -> DehumSchedule:
    return DehumSchedule(
        target=dict.fromkeys(CELLS, target),
        on=dict.fromkeys(CELLS, on),
        source_start=datetime(2026, 6, 17, tzinfo=UTC),
        source_end=datetime(2026, 7, 15, tzinfo=UTC),
    )


@pytest.fixture(autouse=True)
async def home_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("America/New_York")
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(AFTERNOON)


@pytest.fixture
def world(hass: HomeAssistant) -> World:
    hass.states.async_set(HANDS_OFF, "off")
    return World(hass)


async def setup_main(
    hass: HomeAssistant,
    hass_storage: dict,
    *,
    zone: dict[str, Any] | None = None,
    params: bool = False,
    **state: Any,
) -> tuple[Any, Any]:
    entry = make_entry(hass, [zone_data(**(zone or {}))])
    store_zone(hass_storage, entry, "Main", params=PARAMS if params else None, **state)
    coordinator = await setup(hass, entry)
    return entry, coordinator


async def press(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: entity_id}, blocking=True
    )
    await hass.async_block_till_done()


async def set_shadow(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call(
        "switch", "turn_on" if on else "turn_off", {ATTR_ENTITY_ID: SHADOW}, blocking=True
    )
    await hass.async_block_till_done()


def derived(**changes: Any) -> AsyncMock:
    return AsyncMock(return_value=Baselines(schedule(**changes), None))


# --- the snapshot ---


async def test_first_shadow_off_snapshots_from_history(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    hass_storage: dict,
) -> None:
    # Ten days ago the thermostat sat at 68-75 in heat_cool; the dehumidifier
    # ran, targeting 50 percent.
    freezer.move_to(AFTERNOON - timedelta(days=10))
    world.climate(state="heat_cool", target_temp_low=68, target_temp_high=75)
    hass.states.async_set(DEHUM, "on", {"humidity": 50})
    freezer.move_to(AFTERNOON)
    await async_wait_recording_done(hass)

    with patch.object(zone_module, "async_seed_samples", AsyncMock(return_value=[])):
        entry, coordinator = await setup_main(
            hass, hass_storage, zone={CONF_DEHUMIDIFIER: DEHUM}, shadow=True
        )
        zone = zone_named(coordinator)
        assert zone.baseline is None
        assert zone.left_shadow_at is None

        await set_shadow(hass, False)

    now = dt_util.utcnow()
    assert zone.left_shadow_at == now
    baseline = zone.baseline
    assert baseline is not None
    assert baseline.source_end == now
    assert baseline.source_start == now - timedelta(days=BASELINE_DAYS)
    assert set(baseline.heat.values()) == {68.0}
    assert set(baseline.cool.values()) == {75.0}
    assert not baseline.heat_fallback and not baseline.cool_fallback
    assert zone.dehum_baseline is not None
    assert set(zone.dehum_baseline.target.values()) == {50.0}
    assert set(zone.dehum_baseline.on.values()) == {True}
    # Both schedules are stored with the zone state.
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone.zone_id}"]["data"]["state"]
    assert stored["baseline"] == baseline.to_dict()
    assert stored["dehum_baseline"] == zone.dehum_baseline.to_dict()
    assert stored["left_shadow_at"] == now.isoformat()


async def derive_from_history(hass: HomeAssistant) -> Baselines | None:
    await async_wait_recording_done(hass)
    return await async_derive_baselines(
        hass,
        {CONF_UNIT: UNIT_F},
        {CONF_CLIMATE: CLIMATE},
        ComfortSettings(),
        dt_util.utcnow() - timedelta(days=BASELINE_DAYS),
        dt_util.utcnow(),
    )


async def test_history_is_converted_to_the_home_unit(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # A Celsius system with a Fahrenheit home: the thermostat's attributes
    # are Celsius, the schedule is in Fahrenheit.
    hass.config.units = METRIC_SYSTEM
    freezer.move_to(AFTERNOON - timedelta(days=3))
    hass.states.async_set(CLIMATE, "heat_cool", {"target_temp_low": 20, "target_temp_high": 25})
    freezer.move_to(AFTERNOON)

    baselines = await derive_from_history(hass)

    assert baselines is not None
    assert sorted(set(baselines.thermostat.heat.values())) == pytest.approx([68.0])
    assert sorted(set(baselines.thermostat.cool.values())) == pytest.approx([77.0])
    assert baselines.dehum is None


async def test_a_single_setpoint_thermostat_gives_its_temperature_for_both_ends(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(AFTERNOON - timedelta(days=3))
    hass.states.async_set(CLIMATE, "cool", {"temperature": 73})
    freezer.move_to(AFTERNOON)

    baselines = await derive_from_history(hass)

    assert baselines is not None
    assert set(baselines.thermostat.cool.values()) == {73.0}
    assert baselines.thermostat.heat_fallback  # it never heated
    assert not baselines.thermostat.cool_fallback


async def test_failed_history_fetch_leaves_no_baseline(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    # No recorder loaded: one warning, no baseline, and the zone turns on anyway.
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)

    await set_shadow(hass, False)

    assert zone.shadow is False
    assert zone.baseline is None
    assert zone.left_shadow_at is not None  # stored on every shadow-off
    assert "recorder is not loaded" in caplog.text


async def test_snapshot_not_retaken_on_second_shadow_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = derived()

    with patch.object(zone_module, "async_derive_baselines", derive):
        await set_shadow(hass, False)
        first_left = zone.left_shadow_at
        first_baseline = zone.baseline
        assert derive.await_count == 1
        assert first_baseline is not None

        await set_shadow(hass, True)
        freezer.tick(timedelta(hours=2))
        await set_shadow(hass, False)

    assert derive.await_count == 1
    assert zone.baseline is first_baseline
    assert zone.left_shadow_at == first_left + timedelta(hours=2)


async def test_relearn_uses_window_before_left_shadow(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = derived(cool=70.0)

    with patch.object(zone_module, "async_derive_baselines", derive):
        await set_shadow(hass, False)
        left = zone.left_shadow_at
        assert left is not None
        freezer.tick(timedelta(days=3))
        derive.return_value = Baselines(schedule(cool=72.0), None)

        await press(hass, RELEARN)

        # The 28 days ending when shadow mode was left, not now.
        start, end = derive.await_args.args[-2:]
        assert (start, end) == (left - timedelta(days=BASELINE_DAYS), left)
        assert zone.baseline is not None
        assert set(zone.baseline.cool.values()) == {72.0}  # replaced in place

        # In shadow mode again: the 28 days ending now.
        await set_shadow(hass, True)
        freezer.tick(timedelta(hours=1))
        await press(hass, RELEARN)

    start, end = derive.await_args.args[-2:]
    assert end == dt_util.utcnow()
    assert start == end - timedelta(days=BASELINE_DAYS)
    assert derive.await_count == 3


async def test_relearn_failure_keeps_the_baseline(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(
        hass, hass_storage, shadow=False, baseline=schedule().to_dict()
    )
    zone = zone_named(coordinator)
    before = zone.baseline

    with patch.object(zone_module, "async_derive_baselines", AsyncMock(return_value=None)):
        await press(hass, RELEARN)

    assert zone.baseline is before


# --- the sensors ---


async def test_saved_today_is_baseline_minus_hvac(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(
        hass,
        hass_storage,
        shadow=False,
        baseline=schedule().to_dict(),
        left_shadow_at="2026-07-10T12:00:00+00:00",
    )
    zone = zone_named(coordinator)
    coordinator.monitor.add_baseline_cost(zone.zone_id, 1.00)
    coordinator.monitor.add_cost(2.0, 0.25, zone.zone_id)  # HVAC: 0.50
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    zone_state = hass.states.get(SAVED_ZONE)
    assert zone_state is not None
    assert float(zone_state.state) == pytest.approx(0.50)
    assert zone_state.attributes["device_class"] == SensorDeviceClass.MONETARY
    assert zone_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert zone_state.attributes["unit_of_measurement"] == hass.config.currency
    assert zone_state.attributes["last_reset"] == dt_util.start_of_local_day().isoformat()
    attrs = zone_state.attributes
    assert attrs["schedule"] == schedule().to_dict()
    assert (attrs["cool_fallback"], attrs["heat_fallback"]) == (False, False)
    assert attrs["source_start"] == "2026-06-17T00:00:00+00:00"
    assert attrs["source_end"] == "2026-07-15T00:00:00+00:00"
    assert attrs["left_shadow_at"] == "2026-07-10T12:00:00+00:00"
    assert attrs["dehumidifier_included"] is False
    home_state = hass.states.get(SAVED_HOME)
    assert home_state is not None
    assert float(home_state.state) == pytest.approx(0.50)
    assert home_state.attributes["device_class"] == SensorDeviceClass.MONETARY


async def test_saved_today_includes_dehumidifier_both_sides(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(DEHUM, "off", {"humidity": 50})
    entry = make_entry(hass, [zone_data(**{CONF_DEHUMIDIFIER: DEHUM})])
    store_zone(
        hass_storage,
        entry,
        "Main",
        shadow=False,
        baseline=schedule().to_dict(),
        dehum_baseline=dehum_schedule().to_dict(),
    )
    zone_id = next(iter(entry.subentries))
    hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone_id}"]["data"]["humidity"] = _encode_humidity(
        HPARAMS
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert zone.baseline_includes_dehum
    coordinator.monitor.add_baseline_cost(zone.zone_id, 1.00)  # HVAC and dehumidifier
    coordinator.monitor.add_cost(2.0, 0.25, zone.zone_id, dehum_kwh=1.0)  # 0.50 + 0.25
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    state = hass.states.get(SAVED_ZONE)
    assert state is not None
    assert float(state.state) == pytest.approx(1.00 - 0.75)
    assert state.attributes["dehumidifier_included"] is True


async def test_dehum_excluded_without_humidity_model(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    # A dehumidifier and its schedule, but no fitted humidity model: the
    # dehumidifier is out of both sides.
    hass.states.async_set(DEHUM, "off", {"humidity": 50})
    _, coordinator = await setup_main(
        hass,
        hass_storage,
        zone={CONF_DEHUMIDIFIER: DEHUM},
        shadow=False,
        baseline=schedule().to_dict(),
        dehum_baseline=dehum_schedule().to_dict(),
    )
    zone = zone_named(coordinator)
    assert zone.hparams is None
    coordinator.monitor.add_baseline_cost(zone.zone_id, 1.00)
    coordinator.monitor.add_cost(2.0, 0.25, zone.zone_id, dehum_kwh=1.0)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    state = hass.states.get(SAVED_ZONE)
    assert state is not None
    assert float(state.state) == pytest.approx(1.00 - 0.50)
    assert state.attributes["dehumidifier_included"] is False


def test_monitor_saved_today_helper() -> None:
    monitor = ComfortMonitor()
    monitor.add_baseline_cost("z", 1.0)
    monitor.add_baseline_cost("z", float("nan"))  # ignored
    monitor.add_cost(2.0, 0.25, "z", dehum_kwh=1.0)

    assert monitor.zone_baseline_cost_today("z") == pytest.approx(1.0)
    assert monitor.zone_saved_today("z", True) == pytest.approx(0.25)
    assert monitor.zone_saved_today("z", False) == pytest.approx(0.50)
    assert monitor.zone_saved_today("other", True) == 0.0


async def test_no_baseline_unavailable(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=False)
    zone = zone_named(coordinator)
    coordinator.monitor.add_cost(2.0, 0.25, zone.zone_id)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert zone.saved_today() is None
    assert coordinator.saved_today is None
    for entity_id in (SAVED_ZONE, SAVED_HOME):
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == STATE_UNAVAILABLE


async def test_home_saved_today_sums_the_zones_with_a_baseline(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    world.climate("climate.second")
    entry = make_entry(hass, [zone_data("Main"), zone_data("Second", "climate.second")])
    store_zone(hass_storage, entry, "Main", shadow=False, baseline=schedule().to_dict())
    coordinator = await setup(hass, entry)
    main, second = zone_named(coordinator, "Main"), zone_named(coordinator, "Second")
    coordinator.monitor.add_baseline_cost(main.zone_id, 1.0)
    coordinator.monitor.add_baseline_cost(second.zone_id, 5.0)  # no baseline: not counted
    coordinator.monitor.add_cost(1.0, 0.25, main.zone_id)
    coordinator.async_update_listeners()
    await hass.async_block_till_done()

    assert coordinator.saved_today == pytest.approx(0.75)
    state = hass.states.get(SAVED_HOME)
    assert state is not None
    assert float(state.state) == pytest.approx(0.75)


# --- accumulating the baseline ---


async def test_baseline_cost_accumulates_per_sampled_step(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(hvac_action="cooling", current_temperature=76)
    _, coordinator = await setup_main(
        hass, hass_storage, params=True, shadow=True, baseline=schedule(cool=70.0).to_dict()
    )
    zone = zone_named(coordinator)

    await run_cycle(hass, freezer, coordinator)
    (first,) = zone.samples
    e_cool, e_heat, t_next = baseline_step(PARAMS, first.t_in, first.t_out, 70.0, 60.0)
    assert e_cool > 0  # the baseline cools: 76 F against a 70 F setpoint
    price = 0.15
    assert coordinator.monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(
        (e_cool + e_heat) * price
    )
    assert zone.baseline_t == pytest.approx(t_next)  # also in shadow mode

    # The next step starts from the baseline's own temperature, not the real one.
    await run_cycle(hass, freezer, coordinator)
    second = zone.samples[-1]
    e_cool_2, e_heat_2, t_next_2 = baseline_step(PARAMS, t_next, second.t_out, 70.0, 60.0)
    assert coordinator.monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(
        (e_cool + e_heat + e_cool_2 + e_heat_2) * price
    )
    assert zone.baseline_t == pytest.approx(t_next_2)
    assert coordinator.monitor.zone_saved_today(zone.zone_id, False) == pytest.approx(
        coordinator.monitor.zone_baseline_cost_today(zone.zone_id)
        - coordinator.monitor.zone_hvac_cost_today(zone.zone_id)
    )


async def test_baseline_temperature_resets_to_the_real_one_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 23, 30, tzinfo=TZ))
    world.climate(hvac_action="cooling", current_temperature=76)
    _, coordinator = await setup_main(
        hass, hass_storage, params=True, shadow=True, baseline=schedule(cool=70.0).to_dict()
    )
    zone = zone_named(coordinator)

    await run_cycle(hass, freezer, coordinator)  # 23:45: samples 23:30
    await run_cycle(hass, freezer, coordinator)  # 00:00: samples 23:45
    assert zone.baseline_t is not None
    assert abs(zone.baseline_t - 79) > 1  # it has drifted from what the room will read
    world.climate(current_temperature=79)
    await run_cycle(hass, freezer, coordinator)  # 00:15: samples 00:00, a new day

    midnight = zone.samples[-1]
    assert dt_util.as_local(midnight.t).hour == 0
    _, _, expected = baseline_step(PARAMS, midnight.t_in, midnight.t_out, 70.0, 60.0)
    assert zone.baseline_t == pytest.approx(expected)


async def test_baseline_dehumidifier_runs_with_its_schedule_and_the_model(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(DEHUM, "off", {"humidity": 50})
    world.climate(hvac_action="idle", current_temperature=76, current_humidity=70)
    entry = make_entry(
        hass, [zone_data(**{CONF_DEHUMIDIFIER: DEHUM, CONF_DEHUM_RATED_W: 400})]
    )
    store_zone(
        hass_storage,
        entry,
        "Main",
        params=PARAMS,
        shadow=True,
        baseline=schedule(cool=90.0, heat=50.0).to_dict(),  # the thermostat idles
        dehum_baseline=dehum_schedule(target=50.0).to_dict(),
    )
    zone_id = next(iter(entry.subentries))
    hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone_id}"]["data"]["humidity"] = _encode_humidity(
        HPARAMS
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)

    await run_cycle(hass, freezer, coordinator)

    (sample,) = zone.samples
    assert sample.rh_in is not None and sample.rh_in > 50
    # Above its target and on: one full step of the 400 W unit (0.1 kWh), and
    # the thermostat idles, so that is the whole baseline.
    assert coordinator.monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(
        0.1 * 0.15
    )
    assert zone.saved_today() == pytest.approx(0.1 * 0.15)  # the real unit did not run


# --- persistence ---


async def test_baseline_survives_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = AsyncMock(return_value=Baselines(schedule(cool=71.5), dehum_schedule(45.0)))
    with patch.object(zone_module, "async_derive_baselines", derive):
        await set_shadow(hass, False)
    coordinator.monitor.add_baseline_cost(zone.zone_id, 0.40)
    saved = (zone.baseline, zone.dehum_baseline, zone.left_shadow_at)
    assert all(item is not None for item in saved)
    await coordinator._async_save(force=True)

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    zone = zone_named(entry.runtime_data)
    assert (zone.baseline, zone.dehum_baseline, zone.left_shadow_at) == saved
    assert zone.shadow is False
    assert entry.runtime_data.monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(
        0.40
    )
    # A restart does not take another snapshot.
    with patch.object(zone_module, "async_derive_baselines", derive):
        await set_shadow(hass, True)
        await set_shadow(hass, False)
    assert derive.await_count == 1


async def test_a_malformed_stored_baseline_is_dropped(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    _, coordinator = await setup_main(
        hass, hass_storage, shadow=False, baseline={"cool": {}}, dehum_baseline="nonsense"
    )
    zone = zone_named(coordinator)

    assert zone.baseline is None
    assert zone.dehum_baseline is None
    assert "ignoring the stored baseline" in caplog.text


def test_monitor_baseline_cost_round_trip_and_old_data() -> None:
    monitor = ComfortMonitor()
    monitor.add_baseline_cost("z", 0.5)
    monitor.add_baseline_cost("gone", 0.25)

    restored = ComfortMonitor.from_dict(monitor.to_dict())
    assert restored is not None
    assert restored.zone_baseline_cost_today("z") == pytest.approx(0.5)

    old = monitor.to_dict()
    del old["zone_baseline_cost"]
    older = ComfortMonitor.from_dict(old)
    assert older is not None
    assert older.zone_baseline_cost_today("z") == 0.0

    restored.retain({"z"})
    assert restored.zone_baseline_cost_today("gone") == 0.0
    assert "gone" not in restored.to_dict()["zone_baseline_cost"]

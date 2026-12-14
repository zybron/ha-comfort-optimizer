"""Tests for the historical-setpoint baseline and the Est. saved sensors (baseline.py, zone.py)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder import history as recorder_history
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant.components.recorder.common import async_wait_recording_done

from custom_components.comfort_optimizer import zone as zone_module
from custom_components.comfort_optimizer.baseline import (
    BASELINE_DAYS,
    Baselines,
    _setpoint,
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
from custom_components.comfort_optimizer.core.types import (
    ComfortSettings,
    HumidityParams,
    Sample,
)
from custom_components.comfort_optimizer.core.validation import UNIT_F
from custom_components.comfort_optimizer.monitor import ComfortMonitor
from custom_components.comfort_optimizer.store import _encode_humidity
from custom_components.comfort_optimizer.zone import ZoneStatus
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
    await settle_baseline(hass)


async def settle_baseline(hass: HomeAssistant) -> None:
    """Wait for the zones' background baseline learns."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        for zone in entry.runtime_data.zones.values():
            if zone._baseline_task is not None:
                await zone._baseline_task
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


class GatedDerive:
    """A fake history read that waits for `gate`, and counts how many run at once."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.calls = 0
        self.active = 0
        self.peak = 0

    async def __call__(self, *_args: Any) -> Baselines:
        self.calls += 1
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await self.gate.wait()
        finally:
            self.active -= 1
        return Baselines(schedule(), None)


async def yield_to_loop(times: int = 50) -> None:
    """Let ready tasks run (the clock is frozen, so a timed sleep would never end)."""
    for _ in range(times):
        await asyncio.sleep(0)


async def wait_until(condition: Any) -> None:
    for _ in range(500):
        if condition():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition not reached")


async def test_shadow_off_does_not_wait_for_the_history_and_keeps_the_regain(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = GatedDerive()

    with (
        patch.object(zone_module, "async_derive_baselines", derive),
        patch.object(zone.climate, "adopt_state", wraps=zone.climate.adopt_state) as adopt,
        patch.object(zone.climate, "apply", wraps=zone.climate.apply) as apply,
    ):
        switch = asyncio.create_task(zone.async_set_shadow(False))
        await hass.async_block_till_done()
        await yield_to_loop(200)
        assert switch.done(), "async_set_shadow waited for the history read"
        await wait_until(lambda: derive.calls == 1)
        assert zone.shadow is False
        assert zone.left_shadow_at is not None
        assert zone.baseline is None  # the read is still in flight

        # Cycles while it is: the regain of control is consumed as usual (the
        # zone writes, or adopts the device's settings), not lost, and the
        # zone is not paused for a "manual change".
        await run_cycle(hass, freezer, coordinator)
        assert apply.call_count + adopt.call_count >= 1
        assert zone.pause_until is None and zone.status is not ZoneStatus.PAUSED_MANUAL

        derive.gate.set()
        await settle_baseline(hass)
    assert zone.baseline is not None


async def test_unload_cancels_a_running_baseline_learn(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    entry, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = GatedDerive()

    with patch.object(zone_module, "async_derive_baselines", derive):
        await zone.async_set_shadow(False)
        await wait_until(lambda: derive.calls == 1)
        task = zone._baseline_task
        assert task is not None

        assert await hass.config_entries.async_unload(entry.entry_id)

    assert task.cancelled()
    assert derive.active == 0


async def test_two_baseline_learns_never_run_at_once(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = GatedDerive()

    with patch.object(zone_module, "async_derive_baselines", derive):
        await zone.async_set_shadow(False)  # the first learn, in the background
        await wait_until(lambda: derive.calls == 1)
        relearn = asyncio.create_task(zone.async_relearn_baseline())
        await yield_to_loop()
        assert derive.calls == 1  # the second waits for the first

        derive.gate.set()
        await relearn
        await settle_baseline(hass)

    assert derive.calls == 2
    assert derive.peak == 1


async def test_a_raising_recorder_keeps_the_baseline_and_warns(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    world: World,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with patch.object(zone_module, "async_seed_samples", AsyncMock(return_value=[])):
        _, coordinator = await setup_main(
            hass, hass_storage, shadow=False, baseline=schedule().to_dict()
        )
        zone = zone_named(coordinator)
        before = zone.baseline
        await async_wait_recording_done(hass)

        with patch.object(
            recorder_history, "get_significant_states", side_effect=RuntimeError("no session")
        ):
            await press(hass, RELEARN)

    assert zone.baseline is before
    assert "Could not read the recorder history of climate.test_main: no session" in caplog.text
    assert "No history of climate.test_main" in caplog.text


@pytest.mark.parametrize(
    ("mode", "attrs", "expected"),
    [
        # heat and cool: the single temperature wins over a stale range.
        ("heat", {"temperature": 70, "target_temp_low": 60, "target_temp_high": 80}, (70, 70)),
        ("cool", {"temperature": 74, "target_temp_low": 60, "target_temp_high": 80}, (74, 74)),
        # ... and without one the range ends do.
        ("heat", {"target_temp_low": 66, "target_temp_high": 78}, (66, 78)),
        ("cool", {"target_temp_low": 66, "target_temp_high": 78}, (66, 78)),
        # heat_cool and auto: the range ends win over a stale single temperature.
        ("heat_cool", {"temperature": 70, "target_temp_low": 66, "target_temp_high": 78}, (66, 78)),
        ("auto", {"temperature": 70, "target_temp_low": 66, "target_temp_high": 78}, (66, 78)),
        # ... and without a range the temperature serves for both.
        ("heat_cool", {"temperature": 70}, (70, 70)),
        ("heat_cool", {"temperature": 70, "target_temp_low": None}, (70, 70)),
        # unavailable states and missing values stay missing.
        ("unavailable", {}, (None, None)),
        ("cool", {}, (None, None)),
    ],
)
def test_setpoint_choice_follows_the_mode(
    mode: str, attrs: dict[str, Any], expected: tuple[float | None, float | None]
) -> None:
    point = _setpoint(State("climate.x", mode, attrs), UNIT_F, UNIT_F)

    assert point.mode == mode
    assert (point.low, point.high) == expected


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
    coordinator.monitor.add_baseline_cost(zone.zone_id, 1.00, 0.50)
    coordinator.monitor.add_cost(9.0, 0.25, zone.zone_id)  # steps the baseline never ran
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


async def dehum_zone(
    hass: HomeAssistant, hass_storage: dict, *, hparams: bool, **state: Any
) -> tuple[Any, Any]:
    """A shadow-mode zone with a dehumidifier that idles its thermostat at 70 percent RH.

    The real dehumidifier is on (0.1 kWh a step); the baseline's schedule
    targets 50 percent, also on. The baseline's thermostat idles.
    """
    hass.states.async_set(DEHUM, "on", {"humidity": 50})
    entry = make_entry(hass, [zone_data(**{CONF_DEHUMIDIFIER: DEHUM, CONF_DEHUM_RATED_W: 400})])
    store_zone(
        hass_storage,
        entry,
        "Main",
        params=PARAMS,
        shadow=True,
        baseline=schedule(cool=90.0, heat=50.0).to_dict(),
        dehum_baseline=dehum_schedule(target=50.0).to_dict(),
        **state,
    )
    if hparams:
        zone_id = next(iter(entry.subentries))
        hass_storage[f"{DOMAIN}.{entry.entry_id}.{zone_id}"]["data"]["humidity"] = (
            _encode_humidity(HPARAMS)
        )
    return entry, await setup(hass, entry)


async def test_saved_today_includes_dehumidifier_both_sides(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(hvac_action="cooling", current_temperature=76, current_humidity=70)
    _, coordinator = await dehum_zone(hass, hass_storage, hparams=True)
    zone = zone_named(coordinator)
    assert zone.baseline_includes_dehum
    monitor = coordinator.monitor

    await run_cycle(hass, freezer, coordinator)

    # Real: cooling 0.75 kWh and the dehumidifier 0.1 kWh. Baseline: the
    # thermostat idles and its dehumidifier runs one 0.1 kWh step.
    assert monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(0.1 * 0.15)
    assert zone.saved_today() == pytest.approx(0.1 * 0.15 - (0.75 + 0.1) * 0.15)
    state = hass.states.get(SAVED_ZONE)
    assert state is not None
    assert float(state.state) == pytest.approx(zone.saved_today())
    assert state.attributes["dehumidifier_included"] is True


async def test_dehum_excluded_without_humidity_model(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    # A dehumidifier and its schedule, but no fitted humidity model: the
    # baseline adds no dehumidifier energy, and the real one is not counted.
    world.climate(hvac_action="cooling", current_temperature=76, current_humidity=70)
    _, coordinator = await dehum_zone(hass, hass_storage, hparams=False)
    zone = zone_named(coordinator)
    assert zone.hparams is None
    monitor = coordinator.monitor

    await run_cycle(hass, freezer, coordinator)

    assert monitor.zone_dehum_cost_today(zone.zone_id) == pytest.approx(0.1 * 0.15)
    assert monitor.zone_baseline_cost_today(zone.zone_id) == 0.0  # no dehumidifier energy
    assert zone.saved_today() == pytest.approx(-0.75 * 0.15)
    state = hass.states.get(SAVED_ZONE)
    assert state is not None
    assert state.attributes["dehumidifier_included"] is False


async def test_dehumidifier_inclusion_flipping_mid_day_keeps_both_sides_on_the_same_steps(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(hvac_action="idle", current_temperature=76, current_humidity=70)
    _, coordinator = await dehum_zone(hass, hass_storage, hparams=False)
    zone = zone_named(coordinator)
    monitor = coordinator.monitor

    await run_cycle(hass, freezer, coordinator)  # no humidity model: left out
    assert zone.saved_today() == 0.0
    zone.hparams = HPARAMS  # fitted meanwhile
    await run_cycle(hass, freezer, coordinator)  # included from this step on

    # The real dehumidifier ran both steps; only the second is compared with
    # the baseline's one 0.1 kWh step.
    assert monitor.zone_dehum_cost_today(zone.zone_id) == pytest.approx(2 * 0.1 * 0.15)
    assert monitor.zone_baseline_cost_today(zone.zone_id) == pytest.approx(0.1 * 0.15)
    assert zone.saved_today() == pytest.approx(0.0)


async def test_baseline_adds_no_dehumidifier_energy_without_a_humidity_model(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(hvac_action="idle", current_temperature=76, current_humidity=70)
    _, coordinator = await dehum_zone(hass, hass_storage, hparams=False)
    zone = zone_named(coordinator)

    await run_cycle(hass, freezer, coordinator)
    await run_cycle(hass, freezer, coordinator)

    assert zone.samples  # steps ran
    assert coordinator.monitor.zone_baseline_cost_today(zone.zone_id) == 0.0


async def test_actual_cost_before_the_snapshot_is_not_counted_against_savings(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(hvac_action="cooling", current_temperature=76)
    _, coordinator = await setup_main(hass, hass_storage, params=True, shadow=True)
    zone = zone_named(coordinator)
    monitor = coordinator.monitor

    await run_cycle(hass, freezer, coordinator)  # a step before any baseline
    assert zone.baseline is None
    assert monitor.zone_hvac_cost_today(zone.zone_id) == pytest.approx(0.75 * 0.15)
    with patch.object(zone_module, "async_derive_baselines", derived(cool=70.0)):
        await set_shadow(hass, False)
    assert zone.baseline is not None
    assert zone.saved_today() == 0.0  # nothing compared yet

    await run_cycle(hass, freezer, coordinator)

    (before, after) = zone.samples[-2:]
    e_cool, e_heat, _ = baseline_step(PARAMS, after.t_in, after.t_out, 70.0, 60.0)
    assert monitor.zone_hvac_cost_today(zone.zone_id) == pytest.approx(2 * 0.75 * 0.15)
    assert zone.saved_today() == pytest.approx((e_cool + e_heat) * 0.15 - 0.75 * 0.15)


async def test_without_a_thermal_model_the_baseline_does_not_run_and_saves_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    # After Reset learning the model is gone: no baseline steps, and the real
    # cost is not held against the savings.
    world.climate(hvac_action="cooling", current_temperature=76)
    _, coordinator = await setup_main(
        hass, hass_storage, params=False, shadow=True, baseline=schedule().to_dict()
    )
    zone = zone_named(coordinator)
    assert zone.params is None

    await run_cycle(hass, freezer, coordinator)

    assert coordinator.monitor.zone_hvac_cost_today(zone.zone_id) > 0
    assert zone.baseline_t is None
    assert zone.saved_today() == 0.0
    state = hass.states.get(SAVED_ZONE)
    assert state is not None
    assert float(state.state) == 0.0


def test_monitor_saved_today_helper() -> None:
    monitor = ComfortMonitor()
    monitor.add_baseline_cost("z", 1.0, 0.25)
    monitor.add_baseline_cost("z", 0.5, 0.25)
    monitor.add_baseline_cost("z", float("nan"), 0.1)  # ignored
    monitor.add_baseline_cost("z", 0.1, float("inf"))  # ignored
    monitor.add_cost(2.0, 0.25, "z", dehum_kwh=1.0)  # not what savings compare with

    assert monitor.zone_baseline_cost_today("z") == pytest.approx(1.5)
    assert monitor.zone_saved_today("z") == pytest.approx(1.0)
    assert monitor.zone_saved_today("other") == 0.0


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
    coordinator.monitor.add_baseline_cost(main.zone_id, 1.0, 0.25)
    coordinator.monitor.add_baseline_cost(second.zone_id, 5.0, 0.0)  # no baseline: not counted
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
    # Both steps ran the baseline: the real cost of the same steps is the whole of today's.
    assert coordinator.monitor.zone_saved_today(zone.zone_id) == pytest.approx(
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
    coordinator.monitor.add_baseline_cost(zone.zone_id, 0.40, 0.15)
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
    assert entry.runtime_data.monitor.zone_saved_today(zone.zone_id) == pytest.approx(0.25)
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
    monitor.add_baseline_cost("z", 0.5, 0.2)
    monitor.add_baseline_cost("gone", 0.25, 0.1)

    restored = ComfortMonitor.from_dict(monitor.to_dict())
    assert restored is not None
    assert restored.zone_baseline_cost_today("z") == pytest.approx(0.5)
    assert restored.zone_saved_today("z") == pytest.approx(0.3)

    old = monitor.to_dict()
    del old["zone_baseline_cost"]
    del old["zone_matched_cost"]
    older = ComfortMonitor.from_dict(old)
    assert older is not None
    assert older.zone_baseline_cost_today("z") == 0.0
    assert older.zone_saved_today("z") == 0.0

    restored.retain({"z"})
    assert restored.zone_baseline_cost_today("gone") == 0.0
    assert "gone" not in restored.to_dict()["zone_baseline_cost"]
    assert "gone" not in restored.to_dict()["zone_matched_cost"]


async def test_a_repeated_turn_off_starts_no_baseline_task(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    # Already off, no baseline yet (the first learn failed): only a real
    # shadow-to-off transition learns, not a no-op turn-off.
    _, coordinator = await setup_main(
        hass, hass_storage, shadow=False, left_shadow_at="2026-07-10T12:00:00+00:00"
    )
    zone = zone_named(coordinator)
    derive = derived()

    with patch.object(zone_module, "async_derive_baselines", derive):
        await zone.async_set_shadow(False)
        await settle_baseline(hass)

    assert zone._baseline_task is None
    assert derive.await_count == 0
    assert zone.baseline is None


async def test_the_first_learn_does_not_overwrite_a_relearn_that_finished_first(
    hass: HomeAssistant, world: World, hass_storage: dict
) -> None:
    _, coordinator = await setup_main(hass, hass_storage, shadow=True)
    zone = zone_named(coordinator)
    derive = derived(cool=72.0)

    with patch.object(zone_module, "async_derive_baselines", derive):
        async with zone._baseline_lock:
            relearn = asyncio.create_task(zone.async_relearn_baseline())
            await yield_to_loop()
            await zone.async_set_shadow(False)  # its first learn queues behind the re-learn
            await yield_to_loop()
        await relearn
        await settle_baseline(hass)

    assert derive.await_count == 1  # the first learn found a baseline and read nothing
    assert zone.baseline is not None
    assert set(zone.baseline.cool.values()) == {72.0}


async def test_a_failing_est_saved_step_does_not_break_the_cycle(
    hass: HomeAssistant,
    world: World,
    hass_storage: dict,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A cost estimate must never change HVAC behaviour: no error status."""
    _, coordinator = await setup_main(hass, hass_storage, shadow=False)
    zone = zone_named(coordinator)
    sample = Sample(
        t=dt_util.utcnow() - timedelta(minutes=15),
        t_in=72.0,
        t_out=80.0,
        e_cool=0.1,
        e_heat=0.0,
        rh_in=None,
        dew_out=None,
        e_dehum=0.0,
        occupied=None,
    )

    with (
        patch.object(zone.sampler, "async_take", AsyncMock(return_value=[sample])),
        patch.object(
            type(zone), "_add_baseline_cost", side_effect=RuntimeError("baseline broke")
        ),
    ):
        await run_cycle(hass, freezer, coordinator)

    assert zone.status is not ZoneStatus.ERROR
    assert zone.last_error is None
    assert sample in zone.samples
    assert "could not add the Est. saved cost" in caplog.text

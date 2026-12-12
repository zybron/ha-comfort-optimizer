"""Tests for the comfort monitor, the comfort alert and cost today (monitor.py, Task 16)."""

from __future__ import annotations

from datetime import datetime, timedelta

from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.comfort_optimizer.core.types import ComfortLimits
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from custom_components.comfort_optimizer.monitor import (
    ALERT_TITLE,
    ComfortMonitor,
    alert_message,
    is_outside,
    zone_counting,
)
from custom_components.comfort_optimizer.zone import ZoneRuntime
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE,
    DEHUM,
    TEMP,
    TZ,
    WINDOW,
    World,
    errors_from,
    make_entry,
    run_cycle,
    setup,
    store_zone,
    stored_home,
    zone_data,
    zone_named,
)
from tests.test_windows_flow import SCRIPT, Inbox

LIMITS = ComfortLimits(70, 78, 50)
ZONE = "zone_a"
OTHER = "zone_b"
MESSAGE = (
    "Main has been outside its comfort range for 30 minutes (now 80F). Comfort Optimizer "
    "could not keep it in range; check the HVAC."
)


@pytest.fixture(autouse=True)
async def home_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("America/New_York")
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to(AFTERNOON)


@pytest.fixture
def world(hass: HomeAssistant) -> World:
    hass.states.async_set("input_boolean.test_hands_off", "off")
    return World(hass)


@pytest.fixture
def inbox(hass: HomeAssistant) -> Inbox:
    return Inbox(hass)


def feed(
    monitor: ComfortMonitor,
    freezer: FrozenDateTimeFactory,
    temps: list[float],
    *,
    minutes: float = 15,
    zone: str = ZONE,
    counting: bool = True,
) -> list[bool]:
    """One update per temperature, `minutes` apart (the first at the current time)."""
    alerts = []
    for i, t_in in enumerate(temps):
        if i:
            freezer.tick(timedelta(minutes=minutes))
        alerts.append(monitor.update(dt_util.utcnow(), zone, t_in, None, LIMITS, counting))
    return alerts


# --- the brief's cases ---


async def test_45_minutes_outside_adds_45_and_alerts_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [79, 79, 79, 79]) == [False, False, True, False]
    assert monitor.minutes(ZONE, "today") == 45
    assert monitor.minutes(ZONE, "month") == 45
    assert monitor.minutes(None, "today") == 45
    assert monitor.minutes(OTHER, "today") == 0


async def test_dip_inside_and_out_again_alerts_again_after_30_minutes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [79, 79, 79]) == [False, False, True]
    # 15 minutes back inside (10 or more) ends the incident; out again starts a new one.
    alerts = feed(monitor, freezer, [79, 77, 77, 79, 79, 79])
    assert alerts == [False, False, False, False, False, True]
    assert monitor.minutes(ZONE, "today") == 75


async def test_not_counted_while_open(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [80] * 6, counting=False) == [False] * 6
    assert monitor.minutes(ZONE, "today") == 0
    # Counting again: the first update adds nothing.
    freezer.tick(timedelta(minutes=15))
    feed(monitor, freezer, [80, 80])
    assert monitor.minutes(ZONE, "today") == 15


async def test_daily_rollover_keeps_the_month(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 23, 30, tzinfo=TZ))
    monitor = ComfortMonitor()
    feed(monitor, freezer, [80, 80])  # to 23:45
    assert monitor.minutes(ZONE, "today") == 15
    feed(monitor, freezer, [80, 80, 80])  # 23:45 again, then 00:00 and 00:15
    assert dt_util.now().strftime("%d %H:%M") == "16 00:15"
    assert monitor.minutes(ZONE, "today") == 30
    assert monitor.minutes(ZONE, "month") == 45

    # Read on a later day with no update: today is 0, the month is kept.
    freezer.move_to(datetime(2026, 7, 20, 12, 0, tzinfo=TZ))
    assert monitor.minutes(ZONE, "today") == 0
    assert monitor.minutes(None, "month") == 45
    # The month change resets the month.
    freezer.move_to(datetime(2026, 8, 1, 0, 5, tzinfo=TZ))
    assert monitor.minutes(ZONE, "month") == 0


async def test_restore_keeps_todays_minutes_and_the_incident(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [80, 80, 80]) == [False, False, True]
    monitor.add_cost(1.0, 0.2)

    restored = ComfortMonitor.from_dict(monitor.to_dict())

    assert restored is not None
    assert restored.to_dict() == monitor.to_dict()
    assert restored.minutes(ZONE, "today") == 30
    assert restored.cost_today == pytest.approx(0.2)
    # The incident goes on: no second alert, and the time counts.
    assert feed(restored, freezer, [80, 80]) == [False, False]  # now, then 15 min later
    assert restored.minutes(ZONE, "today") == 45


async def test_reload_keeps_todays_minutes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(current_temperature=80)
    entry = make_entry(hass, [zone_data()])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    await run_cycle(hass, freezer, coordinator)
    await run_cycle(hass, freezer, coordinator)
    assert coordinator.minutes_outside_today == 30

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.minutes_outside_today == 30
    assert zone_named(coordinator).minutes_outside_today == 30
    await run_cycle(hass, freezer, coordinator)
    assert coordinator.minutes_outside_today == 45
    assert coordinator.monitor.minutes(None, "month") == 45


async def test_zone_costs_sum_to_total(hass: HomeAssistant) -> None:
    monitor = ComfortMonitor()
    monitor.add_cost(2.0, 0.25, "a", dehum_kwh=1.0)
    monitor.add_cost(1.0, 0.5, "b")
    monitor.add_cost(float("nan"), 0.5, "b")
    monitor.add_cost(1.0, 0.1)  # no zone: the total only

    assert monitor.zone_hvac_cost_today("a") == pytest.approx(0.5)
    assert monitor.zone_dehum_cost_today("a") == pytest.approx(0.25)
    assert monitor.zone_cost_today("a") == pytest.approx(0.75)
    assert monitor.zone_cost_today("b") == pytest.approx(0.5)
    assert monitor.zone_dehum_cost_today("b") == 0
    assert monitor.zone_cost_today("unknown") == 0
    assert monitor.cost_today == pytest.approx(0.75 + 0.5 + 0.1)

    restored = ComfortMonitor.from_dict(monitor.to_dict())
    assert restored is not None
    assert restored.zone_cost_today("a") == pytest.approx(0.75)
    assert restored.zone_dehum_cost_today("a") == pytest.approx(0.25)
    assert restored.to_dict() == monitor.to_dict()

    monitor.retain(["a"])  # a removed zone leaves no entry behind
    assert monitor.zone_cost_today("b") == 0
    assert "b" not in monitor.to_dict()["zone_hvac_cost"]


async def test_zone_cost_rolls_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 23, 50, tzinfo=TZ))
    monitor = ComfortMonitor()
    monitor.add_cost(1.0, 0.2, "a", dehum_kwh=1.0)
    assert monitor.zone_cost_today("a") == pytest.approx(0.4)

    freezer.tick(timedelta(minutes=10))  # 00:00
    assert monitor.zone_cost_today("a") == 0
    assert monitor.zone_hvac_cost_today("a") == 0
    assert monitor.zone_dehum_cost_today("a") == 0
    assert monitor.cost_today == 0
    monitor.add_cost(1.0, 0.1, "a")
    assert monitor.zone_cost_today("a") == pytest.approx(0.1)


async def test_old_store_without_zone_costs_loads(hass: HomeAssistant) -> None:
    monitor = ComfortMonitor.from_dict(
        {"date": dt_util.now().date().isoformat(), "cost_today": 1.5, "zones": {}}
    )
    assert monitor is not None
    assert monitor.cost_today == pytest.approx(1.5)
    assert monitor.zone_cost_today("a") == 0

    garbled = ComfortMonitor.from_dict(
        {
            "date": dt_util.now().date().isoformat(),
            "cost_today": 1.5,
            "zones": {},
            "zone_hvac_cost": {"a": "lots", "b": 0.5, 3: 1.0},
            "zone_dehum_cost": [],
        }
    )
    assert garbled is not None
    assert garbled.zone_cost_today("a") == 0
    assert garbled.zone_cost_today("b") == pytest.approx(0.5)


async def test_cost_accumulates_and_resets_at_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 23, 50, tzinfo=TZ))
    monitor = ComfortMonitor()
    monitor.add_cost(0.75, 0.15)
    monitor.add_cost(0.5, 0.4)
    monitor.add_cost(float("nan"), 0.1)
    monitor.add_cost(float("inf"), 0.1)
    assert monitor.cost_today == pytest.approx(0.75 * 0.15 + 0.5 * 0.4)
    monitor.add_cost(1.0, -0.2)  # a negative-price hour is a credit
    assert monitor.cost_today == pytest.approx(0.75 * 0.15 + 0.5 * 0.4 - 0.2)

    freezer.tick(timedelta(minutes=10))  # 00:00
    assert monitor.cost_today == 0
    monitor.add_cost(1.0, 0.1)
    assert monitor.cost_today == pytest.approx(0.1)


# --- the rulings' cases ---


async def test_elapsed_time_is_capped_at_15_minutes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    feed(monitor, freezer, [80, 80], minutes=60)
    assert monitor.minutes(ZONE, "today") == 15
    # Updates between cycles count their own elapsed time, not more.
    feed(monitor, freezer, [80, 80, 80, 80], minutes=2)
    assert monitor.minutes(ZONE, "today") == 21


async def test_time_counts_by_the_previous_reading(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    feed(monitor, freezer, [77, 80], minutes=10)  # inside until it changed
    assert monitor.minutes(ZONE, "today") == 0
    feed(monitor, freezer, [80, 77], minutes=5)  # outside until it changed back
    assert monitor.minutes(ZONE, "today") == 5


async def test_not_counting_ends_the_incident(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [80, 80]) == [False, False]  # 15 minutes
    freezer.tick(timedelta(minutes=15))
    assert monitor.update(dt_util.utcnow(), ZONE, 80, None, LIMITS, False) is False
    freezer.tick(timedelta(minutes=15))
    # A new incident: 30 more minutes, not 15, to the alert.
    assert feed(monitor, freezer, [80, 80, 80]) == [False, False, True]
    assert monitor.update(dt_util.utcnow(), ZONE, None, None, LIMITS, True) is False


async def test_short_dips_neither_end_the_incident_nor_re_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    # Every 5 minutes; noise at the limit dips inside for 5 minutes at a time.
    noisy = [80, 80, 80, 77, 80, 80, 80, 77, 80, 80, 80, 77] * 2
    alerts = feed(monitor, freezer, noisy, minutes=5)
    assert alerts.index(True) == 6  # 30 minutes after the incident started
    assert alerts.count(True) == 1
    # Only the time outside counts: 23 intervals, 5 of them after a dip.
    assert monitor.minutes(ZONE, "today") == (23 - 5) * 5


async def test_dip_of_10_minutes_ends_the_incident(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [80, 80, 77, 77, 77], minutes=5) == [False] * 5
    # Ended at 10 minutes inside: the next spell needs its own 30 minutes.
    assert feed(monitor, freezer, [80] * 7, minutes=5) == [False] * 6 + [True]


async def test_zone_minutes_are_floored_and_the_total_is_their_sum(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    feed(monitor, freezer, [80, 77], minutes=7.5, zone=ZONE)
    feed(monitor, freezer, [80, 77], minutes=7.5, zone=OTHER)
    assert monitor.minutes(ZONE, "today") == 7
    assert monitor.minutes(OTHER, "today") == 7
    assert monitor.minutes(None, "today") == 14
    assert monitor.minutes(None, "month") == 14


def test_humidity_over_goal_plus_5_is_outside() -> None:
    assert is_outside(74, 55.1, LIMITS) is True
    assert is_outside(74, 55, LIMITS) is False
    assert is_outside(74, None, LIMITS) is False
    assert is_outside(69.9, 40, LIMITS) is True
    assert is_outside(78.1, None, LIMITS) is True
    assert is_outside(78, None, LIMITS) is False


async def test_humid_zone_is_counted_and_alerts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    now = dt_util.utcnow
    alerts = []
    for _ in range(3):
        alerts.append(monitor.update(now(), ZONE, 74, 60, LIMITS, True))
        freezer.tick(timedelta(minutes=15))
    assert alerts == [False, False, True]
    assert monitor.minutes(ZONE, "today") == 30


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {"date": "yesterday", "cost_today": 0, "zones": {}},
        {"date": "2026-07-15", "cost_today": "lots", "zones": {}},
        {"date": "2026-07-15", "cost_today": True, "zones": {}},
        {"date": "2026-07-15", "cost_today": float("nan"), "zones": {}},
        {"date": "2026-07-15", "cost_today": float("inf"), "zones": {}},
        {"date": "2026-07-15", "cost_today": 0, "zones": []},
        {"date": "2026-07-15", "cost_today": 0, "zones": {ZONE: {"today": 5}}},
        {
            "date": "2026-07-15",
            "cost_today": 0,
            "zones": {
                ZONE: {
                    "today": float("nan"),
                    "month": 5,
                    "last": None,
                    "outside": False,
                    "incident": None,
                    "alerted": False,
                }
            },
        },
        {
            "date": "2026-07-15",
            "cost_today": 0,
            "zones": {
                ZONE: {
                    "today": 5,
                    "month": 5,
                    "last": "noon",
                    "outside": False,
                    "incident": None,
                    "alerted": False,
                }
            },
        },
    ],
)
def test_malformed_payload_is_none(payload: object) -> None:
    assert ComfortMonitor.from_dict(payload) is None


async def test_malformed_stored_monitor_gives_a_fresh_one_and_one_warning(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    hass.set_state(CoreState.not_running)  # no cycle to change the restored values
    entry = make_entry(hass, [zone_data()])
    zone_id = next(iter(entry.subentries))
    stored_home(
        hass_storage,
        entry,
        {"zone_ids": [zone_id], "monitor": {"date": "2026-07-15", "zones": "x"}},
    )
    coordinator = await setup(hass, entry)

    assert coordinator.minutes_outside_today == 0
    assert coordinator.cost_today == 0
    warnings = [r.getMessage() for r in caplog.records if "could not be read" in r.getMessage()]
    assert warnings == ["Some saved home state could not be read and was reset: monitor"]
    assert errors_from(caplog) == []


async def test_stored_monitor_of_another_day_keeps_the_month(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    hass.set_state(CoreState.not_running)
    entry = make_entry(hass, [zone_data()])
    zone_id = next(iter(entry.subentries))
    count = {
        "today": 20,
        "month": 90,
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
            "monitor": {
                "date": "2026-07-14",
                "cost_today": 1.5,
                "zones": {zone_id: count, "removed_zone": count},
            },
        },
    )
    coordinator = await setup(hass, entry)

    assert coordinator.minutes_outside_today == 0
    assert coordinator.cost_today == 0
    assert coordinator.monitor.minutes(zone_id, "month") == 90
    assert coordinator.monitor.minutes(None, "month") == 90  # the removed zone is gone
    assert not any("could not be read" in r.getMessage() for r in caplog.records)


def test_alert_copy_is_exact_plain_ascii() -> None:
    assert alert_message("Main", 80.0, UNIT_F) == MESSAGE
    assert alert_message("Upstairs", 26.54, UNIT_C) == (
        "Upstairs has been outside its comfort range for 30 minutes (now 26.5C). Comfort "
        "Optimizer could not keep it in range; check the HVAC."
    )
    assert alert_message("Caf\u00e9", 79.5, UNIT_F).startswith("Caf? has been")
    assert ALERT_TITLE == "Comfort alert"


async def test_alert_is_delivered_once_through_the_notify_script(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    world.climate(current_temperature=80)
    entry = make_entry(hass, [zone_data()], notify_script=SCRIPT)
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    for _ in range(4):  # an hour outside
        await run_cycle(hass, freezer, coordinator)

    assert inbox.notices() == [(ALERT_TITLE, MESSAGE, [])]
    assert zone_named(coordinator).minutes_outside_today == 60

    # A reload neither re-sends it nor loses the incident.
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await run_cycle(hass, freezer, entry.runtime_data)
    assert len(inbox.script) == 1
    assert errors_from(caplog) == []


async def test_restart_keeps_the_incident_and_the_alert(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    hass_storage: dict,
) -> None:
    hass.states.async_set(TEMP, "80", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])], notify_script=SCRIPT)
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    for _ in range(2):
        await run_cycle(hass, freezer, coordinator)
    assert len(inbox.script) == 1  # 30 minutes outside
    zone_id = zone_named(coordinator).zone_id

    # A restart: the sensor reports before the first cycle.
    hass.set_state(CoreState.not_running)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set(TEMP, "81", {"unit_of_measurement": UNIT_F})
    await hass.async_block_till_done()
    assert entry.runtime_data.monitor.to_dict()["zones"][zone_id]["incident"] == 30
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)

    assert len(inbox.script) == 1
    assert coordinator.minutes_outside_today == 30 + 5 + 45
    assert coordinator.monitor.to_dict()["zones"][zone_id]["incident"] == 80


async def test_negative_cost_total_survives_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    monitor = ComfortMonitor()
    monitor.add_cost(2.0, -0.1)
    restored = ComfortMonitor.from_dict(monitor.to_dict())
    assert restored is not None
    assert restored.cost_today == pytest.approx(-0.2)


async def test_stored_negative_cost_is_restored(
    hass: HomeAssistant, world: World, hass_storage: dict, caplog: pytest.LogCaptureFixture
) -> None:
    hass.set_state(CoreState.not_running)
    entry = make_entry(hass, [zone_data()])
    zone_id = next(iter(entry.subentries))
    stored_home(
        hass_storage,
        entry,
        {"zone_ids": [zone_id], "monitor": {"date": "2026-07-15", "cost_today": -1.5, "zones": {}}},
    )
    coordinator = await setup(hass, entry)

    assert coordinator.cost_today == -1.5
    assert not any("could not be read" in r.getMessage() for r in caplog.records)


async def test_failed_alert_delivery_only_warns(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    inbox.failing.add("test_phone_one")
    world.climate(current_temperature=80)
    entry = make_entry(
        hass, [zone_data()], notify_mode="services", notify_services=["notify.test_phone_one"]
    )
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)

    assert coordinator.monitor.minutes(None, "today") == 45
    assert any("test_phone_one" in r.getMessage() for r in caplog.records)
    assert errors_from(caplog) == []


async def test_temperature_change_updates_without_a_refresh(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    hass.states.async_set(TEMP, "80", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    with patch.object(coordinator, "_async_cycle", AsyncMock()) as cycle:
        freezer.tick(timedelta(minutes=10))
        hass.states.async_set(TEMP, "77", {"unit_of_measurement": UNIT_F})
        await hass.async_block_till_done()

        assert zone.t_in == 77
        assert coordinator.minutes_outside_today == 10  # outside until the change
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(TEMP, "76", {"unit_of_measurement": UNIT_F})
        await hass.async_block_till_done()
        assert coordinator.minutes_outside_today == 10
    assert cycle.await_count == 0
    assert world.calls == []


async def test_open_windows_and_shadow_are_not_counted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    world.climate(CLIMATE, current_temperature=80)
    hass.states.async_set(WINDOW, "on")
    entry = make_entry(hass, [zone_data(window_sensors=[WINDOW])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)
    assert coordinator.minutes_outside_today == 0

    await zone.async_set_shadow(True)
    await hass.async_block_till_done()
    hass.states.async_set(WINDOW, "off")
    await hass.async_block_till_done()
    for _ in range(3):
        await run_cycle(hass, freezer, coordinator)
    assert coordinator.minutes_outside_today == 0


# --- Task 16 leftovers (Task 17 pre-step) ---


async def test_no_monitor_update_before_the_zone_has_cycled(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World, hass_storage: dict
) -> None:
    """The has_cycled half of the listener guard, on its own.

    Home Assistant has started, but the first cycle failed before the zone
    loop: a reading must not update (and so end) the monitor's state.
    """
    hass.states.async_set(TEMP, "80", {"unit_of_measurement": UNIT_F})
    entry = make_entry(hass, [zone_data(temp_sensors=[TEMP])])
    store_zone(hass_storage, entry, "Main", shadow=False)
    with patch.object(
        ZoneRuntime, "end_pause_if_due", side_effect=RuntimeError("test failure")
    ):
        coordinator = await setup(hass, entry)
        zone = zone_named(coordinator)
        assert coordinator._started
        assert not coordinator.last_update_success
        assert not zone.has_cycled

        with patch.object(
            coordinator.monitor, "update", wraps=coordinator.monitor.update
        ) as update:
            freezer.tick(timedelta(minutes=5))
            hass.states.async_set(TEMP, "81", {"unit_of_measurement": UNIT_F})
            await hass.async_block_till_done()
            assert zone.t_in is None  # not even read
            assert update.call_count == 0

    # Control: once the zone has cycled, the same change does update it.
    await run_cycle(hass, freezer, coordinator)
    assert zone.has_cycled
    with patch.object(coordinator.monitor, "update", wraps=coordinator.monitor.update) as update:
        freezer.tick(timedelta(minutes=5))
        hass.states.async_set(TEMP, "82", {"unit_of_measurement": UNIT_F})
        await hass.async_block_till_done()
        assert update.call_count == 1
        assert zone.t_in == 82


@pytest.mark.parametrize(
    ("later", "minutes", "ended"),
    [(77, 10, True), (80, 5, False)],
    ids=["dip-of-10-ends-it", "back-outside-continues-it"],
)
async def test_restore_mid_dip(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    later: float,
    minutes: float,
    ended: bool,
) -> None:
    monitor = ComfortMonitor()
    assert feed(monitor, freezer, [80, 80, 80]) == [False, False, True]
    freezer.tick(timedelta(minutes=5))
    assert monitor.update(dt_util.utcnow(), ZONE, 77, None, LIMITS, True) is False
    data = monitor.to_dict()
    assert data["zones"][ZONE]["inside_since"] is not None
    assert data["zones"][ZONE]["incident"] == 35

    restored = ComfortMonitor.from_dict(data)

    assert restored is not None
    assert restored.to_dict() == data
    freezer.tick(timedelta(minutes=minutes))
    assert restored.update(dt_util.utcnow(), ZONE, later, None, LIMITS, True) is False
    zone = restored.to_dict()["zones"][ZONE]
    if ended:
        # 10 minutes back inside across the restore: the incident is over,
        # and the next spell outside needs its own 30 minutes.
        assert zone["incident"] is None
        assert zone["alerted"] is False
        assert feed(restored, freezer, [80, 80, 80]) == [False, False, True]
    else:
        # Outside again within 10 minutes: the same incident, no second alert.
        assert zone["incident"] == 40
        assert zone["inside_since"] is None
        assert zone["alerted"] is True
        assert feed(restored, freezer, [80, 80]) == [False, False]


# --- Task 19b ---


async def test_cost_today_includes_the_dehumidifier(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    world.climate(hvac_action="cooling")
    hass.states.async_set(DEHUM, "on", {"device_class": "dehumidifier"})
    entry = make_entry(hass, [zone_data(dehumidifier=DEHUM, dehum_rated_w=400)])
    coordinator = await setup(hass, entry)  # in shadow: the dehumidifier is left on

    await run_cycle(hass, freezer, coordinator)

    sample = zone_named(coordinator).samples[0]
    assert sample.e_cool == pytest.approx(0.75)  # 3 kW for 15 minutes
    assert sample.e_dehum == pytest.approx(0.1)  # 400 W for 15 minutes
    assert coordinator.cost_today == pytest.approx((0.75 + 0.1) * 0.15)


async def test_cycle_splits_zone_cost_into_hvac_and_dehumidifier(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, world: World
) -> None:
    world.climate(hvac_action="cooling")
    hass.states.async_set(DEHUM, "on", {"device_class": "dehumidifier"})
    entry = make_entry(hass, [zone_data(dehumidifier=DEHUM, dehum_rated_w=400)])
    coordinator = await setup(hass, entry)

    await run_cycle(hass, freezer, coordinator)

    zone = zone_named(coordinator)
    sample = zone.samples[0]
    assert sample.e_cool == pytest.approx(0.75)
    assert sample.e_dehum == pytest.approx(0.1)
    monitor = coordinator.monitor
    assert monitor.zone_hvac_cost_today(zone.zone_id) == pytest.approx(
        (sample.e_cool + sample.e_heat) * 0.15
    )
    assert monitor.zone_dehum_cost_today(zone.zone_id) == pytest.approx(0.1 * 0.15)
    assert monitor.zone_cost_today(zone.zone_id) == pytest.approx(
        monitor.zone_hvac_cost_today(zone.zone_id) + monitor.zone_dehum_cost_today(zone.zone_id)
    )
    assert sum(monitor.zone_cost_today(z) for z in coordinator.zones) == pytest.approx(
        coordinator.cost_today
    )


# --- final review M5: a manual pause is not counted ---


async def test_manual_pause_is_not_counted_and_ends_the_incident(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    hass_storage: dict,
) -> None:
    world.climate(current_temperature=80)
    entry = make_entry(hass, [zone_data()], notify_script=SCRIPT)
    store_zone(hass_storage, entry, "Main", shadow=False)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await run_cycle(hass, freezer, coordinator)
    assert zone.minutes_outside_today == 15
    assert coordinator.monitor.to_dict()["zones"][zone.zone_id]["incident"] == 15

    world.climate(target_temp_high=72)  # by hand: a 3-hour pause
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    assert zone_counting(zone, True, False) is False
    for _ in range(4):  # an hour outside, paused
        await run_cycle(hass, freezer, coordinator)

    assert inbox.script == []  # no alert blaming the HVAC
    assert zone.minutes_outside_today == 15
    assert coordinator.monitor.to_dict()["zones"][zone.zone_id]["incident"] is None

    await zone.async_resume()  # the pause ends: its refresh starts counting afresh
    await hass.async_block_till_done()
    assert zone_counting(zone, True, False) is True
    assert zone.minutes_outside_today == 15  # the first update after a gap adds nothing
    await run_cycle(hass, freezer, coordinator)
    assert zone.minutes_outside_today == 30

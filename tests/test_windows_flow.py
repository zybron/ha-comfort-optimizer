"""Tests for the window notices and the window flow (notices.py, Task 15)."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.comfort_optimizer import coordinator as coordinator_module
from custom_components.comfort_optimizer.const import CONF_NOTIFY_SERVICES
from custom_components.comfort_optimizer.coordinator import (
    HomeCoordinator,
    LoggingWindowNotifier,
)
from custom_components.comfort_optimizer.core.windows import (
    NOTIFY_FORGOTTEN,
    NOTIFY_OPEN,
    STATE_CLOSED,
    STATE_OPEN,
    notify_close,
)
from custom_components.comfort_optimizer.monitor import zone_counting
from custom_components.comfort_optimizer.notices import (
    HomeNotifier,
    action_buttons,
    async_notify,
    notice_text,
)
from custom_components.comfort_optimizer.zone import ZoneRuntime, ZoneStatus
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE,
    CLIMATE_2,
    HANDS_OFF,
    OFF_WRITE,
    SAFE_WRITE,
    TZ,
    WINDOW,
    World,
    errors_from,
    make_entry,
    run_cycle,
    settle_debouncer,
    setup,
    store_zone,
    write_issue,
    zone_data,
    zone_named,
)

SCRIPT = "script.test_window_notice"
PERSON = "person.test_one"
PHONE_1 = "notify.test_phone_one"
PHONE_2 = "notify.test_phone_two"
HOME_WINDOW = "binary_sensor.test_home_window"
COOL = "outdoor air can cool the house"
NEAR_LIMIT = "a zone is near a comfort limit"

OPEN_TITLE = "Open the windows"
OPEN_MESSAGE = (
    "Outside air will help right now: outdoor air can cool the house. Open the windows "
    "and sliders, and tap I opened them so the AC pauses."
)
CLOSE_TITLE = "Close the windows"
CLOSE_MESSAGE = (
    "Time to close the windows and sliders: a zone is near a comfort limit. "
    "Tap I closed them to turn the AC back on."
)
SENSOR_OPEN_MESSAGE = (
    "Outside air will help right now: outdoor air can cool the house. Open the windows "
    "and sliders and the AC pauses on its own."
)
SENSOR_CLOSE_MESSAGE = (
    "Time to close the windows and sliders: a zone is near a comfort limit. "
    "The AC turns back on once they are closed."
)
FORGOTTEN_TITLE = "Windows still marked open"
FORGOTTEN_MESSAGE = (
    "The house is still marked open. If the windows are closed, tap I closed them. "
    "Control resumes automatically at 11:30 PM."
)
SENSOR_FORGOTTEN_MESSAGE = (
    "The house is still marked open and the window sensors are not reporting. "
    "Control resumes automatically at 11:30 PM."
)


def open_buttons(entry_id: str) -> list[dict[str, str]]:
    return [
        {"action": f"COMFORT_OPT_OPENED_{entry_id}", "title": "I opened them"},
        {"action": f"COMFORT_OPT_NOT_NOW_{entry_id}", "title": "Not now"},
    ]


def close_buttons(entry_id: str) -> list[dict[str, str]]:
    return [{"action": f"COMFORT_OPT_CLOSED_{entry_id}", "title": "I closed them"}]


# --- fixtures ---


class Advice:
    """What the window advice says (the core decisions are tested in tests/core)."""

    def __init__(self) -> None:
        self.favorable = False
        self.close: str | None = None


class Inbox:
    """Records the notify script and notify service calls."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.script: list[dict[str, Any]] = []
        self.services: list[tuple[str, dict[str, Any]]] = []
        self.failing: set[str] = set()
        self.times: list[datetime] = []
        hass.states.async_set(SCRIPT, "off")
        hass.services.async_register("script", "turn_on", self._script)
        for service in ("test_phone_one", "test_phone_two"):
            hass.services.async_register("notify", service, self._notify)

    async def _script(self, call: ServiceCall) -> None:
        self.script.append(dict(call.data))
        self.times.append(dt_util.utcnow())

    async def _notify(self, call: ServiceCall) -> None:
        if call.service in self.failing:
            raise HomeAssistantError("test notify failure")
        self.services.append((call.service, dict(call.data)))

    def notices(self) -> list[tuple[str, str, list[dict[str, str]]]]:
        return [
            (c["variables"]["title"], c["variables"]["message"], c["variables"]["actions"])
            for c in self.script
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


@pytest.fixture
def inbox(hass: HomeAssistant) -> Inbox:
    return Inbox(hass)


@pytest.fixture
def advice(monkeypatch: pytest.MonkeyPatch) -> Advice:
    state = Advice()
    monkeypatch.setattr(
        coordinator_module,
        "open_favorable",
        lambda *args: (state.favorable, COOL if state.favorable else "outdoor air would not help"),
    )
    monkeypatch.setattr(coordinator_module, "close_reason", lambda *args: state.close)
    return state


def script_entry(hass: HomeAssistant, hass_storage: dict, **options: Any) -> MockConfigEntry:
    """A home with one controlled zone that notifies through the script."""
    zone_options = options.pop("zone", {})
    options = {"notify_script": SCRIPT, "people": [PERSON], **options}
    entry = make_entry(hass, [zone_data(**zone_options)], **options)
    store_zone(hass_storage, entry, "Main", shadow=False)
    return entry


async def tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: float = 15) -> None:
    """Let time pass so the scheduled 15-minute cycle runs (a background task)."""
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def tap(hass: HomeAssistant, action: Any) -> None:
    """A mobile notification button press."""
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done()


# --- the brief's cases ---


async def test_favorable_cycle_sends_the_open_notice_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    advice.favorable = True
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    assert isinstance(coordinator.notifier, HomeNotifier)
    await tick(hass, freezer)
    await tick(hass, freezer)

    assert inbox.script == [
        {
            "entity_id": SCRIPT,
            "variables": {
                "people": [PERSON],
                "presence_filter": "home",
                "title": OPEN_TITLE,
                "message": OPEN_MESSAGE,
                "actions": open_buttons(entry.entry_id),
            },
        }
    ]


async def test_opened_button_pauses_and_records_the_mode(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")

    assert world.climate_calls() == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.state == STATE_OPEN
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


async def test_buttons_update_the_switch_and_status_at_once(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    # A button press changes the window state outside the cycle: the entities
    # must show it now, not at the next 15-minute refresh.
    entry = script_entry(hass, hass_storage)
    await setup(hass, entry)
    switch = "switch.comfort_optimizer_windows_open"
    status = "sensor.main_status"
    assert hass.states.get(switch).state == "off"
    before = hass.states.get(status).state
    assert before != "windows_open"

    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert hass.states.get(switch).state == "on"
    assert hass.states.get(status).state == "windows_open"

    await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")
    assert hass.states.get(switch).state == "off"
    assert hass.states.get(status).state == before


async def test_button_status_follows_the_cycle_priority(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    hass.states.async_set(WINDOW, "off")
    entry = script_entry(hass, hass_storage, zone={"window_sensors": [WINDOW]})
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    opened, closed = f"COMFORT_OPT_OPENED_{entry.entry_id}", f"COMFORT_OPT_CLOSED_{entry.entry_id}"

    # Hands-off outranks open windows.
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.HANDS_OFF
    await tap(hass, opened)
    assert zone.status is ZoneStatus.HANDS_OFF
    await tap(hass, closed)
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    assert zone.status is not ZoneStatus.WINDOWS_OPEN

    # The zone's own window keeps it open after the house closes.
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    await tap(hass, opened)
    await tap(hass, closed)
    assert zone.status is ZoneStatus.WINDOWS_OPEN
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "off")
    await hass.async_block_till_done()

    # A running manual pause shows again once the house closes.
    await tap(hass, opened)
    zone.pause_until = dt_util.utcnow() + timedelta(hours=1)
    await tap(hass, closed)
    assert zone.status is ZoneStatus.PAUSED_MANUAL


async def test_close_notice_then_two_reminders_30_minutes_apart(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    await setup(hass, entry)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    advice.close = NEAR_LIMIT

    for _ in range(10):  # 2.5 hours of cycles
        await tick(hass, freezer)

    buttons = close_buttons(entry.entry_id)
    assert inbox.notices() == [
        (CLOSE_TITLE, CLOSE_MESSAGE, buttons),
        (CLOSE_TITLE, f"Reminder: {CLOSE_MESSAGE}", buttons),
        (CLOSE_TITLE, f"Reminder: {CLOSE_MESSAGE}", buttons),
    ]
    first, second, third = inbox.times
    assert second - first == timedelta(minutes=30)
    assert third - first == timedelta(minutes=60)


async def test_closed_button_restores_the_previous_mode(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    prev = coordinator.windows.prev_modes[zone.zone_id]
    assert prev == "heat_cool"
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")

    assert world.climate_calls()[0] == ("climate.set_hvac_mode", {"hvac_mode": prev})
    assert hass.states.get(CLIMATE).state != "off"
    assert coordinator.windows.state == STATE_CLOSED
    assert coordinator.windows.prev_modes == {}


async def test_forgotten_reminder_at_2300_and_auto_clear_at_2330(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 22, 0, tzinfo=TZ))
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert hass.states.get(CLIMATE).state == "off"

    for _ in range(4):  # to 23:00
        await tick(hass, freezer)
    assert dt_util.now().strftime("%H:%M") == "23:00"
    assert inbox.notices() == [
        (FORGOTTEN_TITLE, FORGOTTEN_MESSAGE, close_buttons(entry.entry_id))
    ]
    await tick(hass, freezer)  # 23:15: still open, no second reminder
    assert coordinator.windows.state == STATE_OPEN
    world.calls.clear()

    await tick(hass, freezer)  # 23:30
    assert coordinator.windows.state == STATE_CLOSED
    assert world.climate_calls()[0] == ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert len(inbox.script) == 1


@pytest.mark.parametrize(
    "action",
    [
        "COMFORT_OPT_OPENED_another_entry",
        "COMFORT_OPT_NOT_NOW_another_entry",
        "COMFORT_OPT_CLOSED_another_entry",
        "COMFORT_OPT_OPENED_",
        "COMFORT_OPT_SHUT_{id}",
        "COMFORT_OPT_OPENED_{id}x",
        "OPENED_{id}",
        None,
        42,
    ],
)
async def test_other_or_malformed_actions_are_ignored(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
    action: Any,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    world.calls.clear()
    if isinstance(action, str):
        action = action.format(id=entry.entry_id)

    await tap(hass, action)
    hass.bus.async_fire("mobile_app_notification_action", {})
    await hass.async_block_till_done()

    assert world.calls == []
    assert coordinator.windows.state == STATE_CLOSED
    assert coordinator.windows.snooze_until is None
    assert errors_from(caplog) == []


async def test_sensor_mode_notice_has_no_buttons_and_the_sensor_pauses(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    hass.states.async_set(WINDOW, "off")
    advice.favorable = True
    entry = script_entry(hass, hass_storage, home_window_sensors=[WINDOW])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert inbox.notices() == [(OPEN_TITLE, SENSOR_OPEN_MESSAGE, [])]
    world.calls.clear()

    hass.states.async_set(WINDOW, "on")  # requests a cycle
    await tick(hass, freezer, minutes=1)

    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.state == STATE_OPEN
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    assert zone.status is ZoneStatus.WINDOWS_OPEN

    advice.close = NEAR_LIMIT
    await tick(hass, freezer)
    await tick(hass, freezer)
    await tick(hass, freezer)  # 30 minutes after the first close notice
    assert inbox.notices()[1:] == [
        (CLOSE_TITLE, SENSOR_CLOSE_MESSAGE, []),
        (CLOSE_TITLE, f"Reminder: {SENSOR_CLOSE_MESSAGE}", []),
    ]


async def test_reload_while_open_keeps_the_hvac_off_and_the_state_open(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    advice.favorable = True
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone_id = zone_named(coordinator).zone_id
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await tick(hass, freezer)
    assert zone_named(coordinator).status is ZoneStatus.WINDOWS_OPEN
    assert len(inbox.script) == 1  # the open notice, before the tap
    world.calls.clear()

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    await tick(hass, freezer)

    assert world.calls == []
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.state == STATE_OPEN
    assert coordinator.windows.prev_modes == {zone_id: "heat_cool"}
    assert zone_named(coordinator).status is ZoneStatus.WINDOWS_OPEN
    assert len(inbox.script) == 1


async def test_reload_does_not_resend_the_open_notice(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    advice.favorable = True
    entry = script_entry(hass, hass_storage)
    await setup(hass, entry)
    assert len(inbox.script) == 1

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await tick(hass, freezer)

    assert len(inbox.script) == 1
    assert entry.runtime_data.windows.notified_this_spell is True


# --- the rulings' cases ---


async def test_not_now_button_snoozes_the_open_notice(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)

    await tap(hass, f"COMFORT_OPT_NOT_NOW_{entry.entry_id}")
    assert coordinator.windows.snooze_until is not None
    advice.favorable = True
    await tick(hass, freezer)
    assert inbox.script == []


async def test_windows_switch_hook_opens_and_closes(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    world.calls.clear()

    await coordinator.async_set_windows_open(True)
    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.state == STATE_OPEN
    world.calls.clear()

    await coordinator.async_set_windows_open(False)
    assert world.climate_calls()[0] == ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})
    assert coordinator.windows.state == STATE_CLOSED


async def test_services_mode_sends_to_each_service_despite_a_failure(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    inbox.failing.add("test_phone_one")
    advice.favorable = True
    entry = script_entry(
        hass,
        hass_storage,
        notify_mode="services",
        notify_services=[PHONE_1, "not_a_service", PHONE_2],
    )
    await setup(hass, entry)

    assert inbox.script == []
    assert inbox.services == [
        (
            "test_phone_two",
            {
                "title": OPEN_TITLE,
                "message": OPEN_MESSAGE,
                "data": {"actions": open_buttons(entry.entry_id)},
            },
        )
    ]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("not_a_service" in w for w in warnings)
    assert any(PHONE_1 in w for w in warnings)
    assert errors_from(caplog) == []


async def test_services_mode_omits_data_without_buttons(
    hass: HomeAssistant, inbox: Inbox
) -> None:
    cfg = {"notify_mode": "services", CONF_NOTIFY_SERVICES: [PHONE_2]}
    await async_notify(hass, cfg, "Title", "Message", [])
    await async_notify(hass, cfg, "Title", "Message", None)
    assert inbox.services == [("test_phone_two", {"title": "Title", "message": "Message"})] * 2


async def test_missing_script_warns_and_the_flow_goes_on(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    advice.favorable = True
    entry = script_entry(hass, hass_storage, notify_script="script.test_missing")
    coordinator = await setup(hass, entry)

    assert inbox.script == []
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("script.test_missing" in w for w in warnings)
    assert errors_from(caplog) == []
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert coordinator.windows.state == STATE_OPEN


async def test_failing_script_call_only_warns(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError("test script failure")

    hass.states.async_set(SCRIPT, "off")
    hass.services.async_register("script", "turn_on", fail)
    await async_notify(hass, {"notify_script": SCRIPT}, "Title", "Message", None)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("test script failure" in w for w in warnings)


async def test_no_delivery_target_makes_no_call(
    hass: HomeAssistant, inbox: Inbox, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.comfort_optimizer")
    await async_notify(hass, {"notify_mode": "script", "notify_script": None}, "T", "M", None)
    await async_notify(hass, {"notify_mode": "services", CONF_NOTIFY_SERVICES: []}, "T", "M", None)
    assert inbox.script == []
    assert inbox.services == []
    ours = [r for r in caplog.records if r.name.startswith("custom_components.comfort_optimizer")]
    assert [r.levelno for r in ours] == [logging.DEBUG, logging.DEBUG]


def test_copy_without_a_reason() -> None:
    assert notice_text(NOTIFY_OPEN, None) == (
        OPEN_TITLE,
        "Outside air will help right now. Open the windows and sliders, and tap I opened "
        "them so the AC pauses.",
        "open",
    )
    assert notice_text(notify_close(0), "") == (
        CLOSE_TITLE,
        "Time to close the windows and sliders. Tap I closed them to turn the AC back on.",
        "close",
    )
    assert notice_text(notify_close(2), None)[1] == (
        "Reminder: Time to close the windows and sliders. Tap I closed them to turn the AC "
        "back on."
    )
    assert notice_text(NOTIFY_FORGOTTEN, "ignored") == (
        FORGOTTEN_TITLE,
        FORGOTTEN_MESSAGE,
        "close",
    )


def test_action_buttons() -> None:
    assert action_buttons("abc", "open") == open_buttons("abc")
    assert action_buttons("abc", "close") == close_buttons("abc")
    assert action_buttons("abc", "open", sensors_mode=True) == []
    assert action_buttons("abc", "close", sensors_mode=True) == []


def test_copy_is_plain_ascii() -> None:
    for action in (NOTIFY_OPEN, notify_close(0), notify_close(1), NOTIFY_FORGOTTEN):
        for sensors_mode in (False, True):
            for reason in (COOL, "caf\u00e9 air \u2192 cooler \U0001f600"):
                title, message, _ = notice_text(action, reason, sensors_mode=sensors_mode)
                assert (title + message).isascii()
    assert notice_text(NOTIFY_OPEN, "caf\u00e9")[1].startswith(
        "Outside air will help right now: caf?. "
    )


def test_sensor_copy_without_a_reason() -> None:
    assert notice_text(NOTIFY_OPEN, None, sensors_mode=True)[1] == (
        "Outside air will help right now. Open the windows and sliders and the AC pauses "
        "on its own."
    )
    assert notice_text(notify_close(1), "", sensors_mode=True)[1] == (
        "Reminder: Time to close the windows and sliders. The AC turns back on once they "
        "are closed."
    )


async def test_double_tap_changes_nothing_more(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")

    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


async def test_tap_affects_only_its_own_entry(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    world.climate(CLIMATE_2)
    first = script_entry(hass, hass_storage)
    second = make_entry(
        hass,
        [zone_data("Upstairs", CLIMATE_2)],
        unique_id="test_second_home",
        notify_script=SCRIPT,
    )
    store_zone(hass_storage, second, "Upstairs", shadow=False)
    one = await setup(hass, first)  # sets up every entry of the domain
    two = second.runtime_data
    assert one is not two
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_OPENED_{second.entry_id}")

    assert world.climate_calls(CLIMATE_2) == [OFF_WRITE]
    assert world.climate_calls(CLIMATE) == []
    assert two.windows.state == STATE_OPEN
    assert one.windows.state == STATE_CLOSED
    assert hass.states.get(CLIMATE).state == "heat_cool"


async def test_windows_switch_is_a_no_op_in_sensor_mode(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    hass.states.async_set(WINDOW, "off")
    entry = script_entry(hass, hass_storage, home_window_sensors=[WINDOW])
    coordinator = await setup(hass, entry)
    world.calls.clear()

    await coordinator.async_set_windows_open(True)

    assert world.calls == []
    assert coordinator.windows.state == STATE_CLOSED


async def test_logging_notifier_stays_the_default(hass: HomeAssistant) -> None:
    entry = make_entry(hass, [])
    assert isinstance(HomeCoordinator(hass, entry).notifier, LoggingWindowNotifier)


# --- Task 15 leftovers (Task 16 pre-step) ---


def test_sensor_mode_forgotten_copy() -> None:
    assert notice_text(NOTIFY_FORGOTTEN, "ignored", sensors_mode=True) == (
        FORGOTTEN_TITLE,
        SENSOR_FORGOTTEN_MESSAGE,
        "close",
    )


async def test_sensor_mode_forgotten_notice_has_no_buttons(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 22, 0, tzinfo=TZ))
    hass.states.async_set(WINDOW, "off")
    entry = script_entry(hass, hass_storage, home_window_sensors=[WINDOW])
    coordinator = await setup(hass, entry)
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")
    await hass.async_block_till_done()
    assert coordinator.windows.state == STATE_OPEN
    hass.states.async_set(WINDOW, "unavailable")  # the sensors stop reporting
    await hass.async_block_till_done()

    for _ in range(4):  # to 23:00
        await tick(hass, freezer)

    assert inbox.notices() == [(FORGOTTEN_TITLE, SENSOR_FORGOTTEN_MESSAGE, [])]


async def test_sensor_close_does_not_pause_then_resume(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    hass.states.async_set(WINDOW, "off")
    entry = script_entry(hass, hass_storage, home_window_sensors=[WINDOW])
    coordinator = await setup(hass, entry)
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")  # opened out of control: nothing paused
    await hass.async_block_till_done()
    assert coordinator.windows.state == STATE_OPEN
    assert coordinator.windows.prev_modes == {}
    await settle_debouncer(hass)
    world.calls.clear()

    # Back in control in the same cycle that first sees the sensor closed.
    async with coordinator._lock:  # the refresh waits until both have changed
        hass.states.async_set(WINDOW, "off")
        hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    await settle_debouncer(hass)

    assert coordinator.windows.state == STATE_CLOSED
    assert OFF_WRITE not in world.climate_calls()


async def test_unreporting_sensors_count_as_open_for_the_missing_off(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    hass.states.async_set(WINDOW, "off")
    entry = script_entry(hass, hass_storage, home_window_sensors=[WINDOW])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    hass.states.async_set(WINDOW, "on")  # opened out of control: nothing paused
    await hass.async_block_till_done()
    assert coordinator.windows.prev_modes == {}
    await settle_debouncer(hass)
    world.calls.clear()

    # Back in control while the sensor stops reporting: still open.
    async with coordinator._lock:  # the refresh waits until both have changed
        hass.states.async_set(WINDOW, "unavailable")
        hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    await settle_debouncer(hass)

    assert coordinator.windows.state == STATE_OPEN
    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


async def test_failed_windows_off_is_retried_on_the_next_cycle(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    world.calls.clear()

    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError("test failure")

    hass.services.async_register("climate", "set_hvac_mode", fail)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert coordinator.windows.state == STATE_OPEN
    assert write_issue(hass, zone) is not None
    assert coordinator.windows.prev_modes == {}
    assert hass.states.get(CLIMATE).state == "heat_cool"

    hass.services.async_register("climate", "set_hvac_mode", world._climate)
    await tick(hass, freezer)

    assert world.climate_calls() == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


async def test_manual_pause_ending_while_open_pauses_again_and_keeps_the_mode(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await coordinator.async_window_user_action("OPENED")
    await run_cycle(hass, freezer, coordinator)  # verifies the "off"
    world.climate(state="cool", temperature=72)  # by hand: a 3 h pause
    await hass.async_block_till_done()
    assert zone.pause_until is not None
    world.calls.clear()

    await run_cycle(hass, freezer, coordinator, minutes=180)  # the pause ends, still open

    assert world.climate_calls() == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    world.calls.clear()
    await coordinator.async_window_user_action("CLOSED")
    assert world.climate_calls()[0] == ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})


async def test_resume_press_while_open_pauses_again(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await coordinator.async_window_user_action("OPENED")
    await run_cycle(hass, freezer, coordinator)
    world.climate(state="cool", temperature=72)  # by hand
    await hass.async_block_till_done()
    world.calls.clear()

    await settle_debouncer(hass)
    await zone.async_resume()
    await hass.async_block_till_done()

    assert world.climate_calls() == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}


@pytest.mark.parametrize("how", ["disable", "unload"])
async def test_release_right_after_opened_keeps_the_hvac_off(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict, how: str
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    await coordinator.async_window_user_action("OPENED")
    assert hass.states.get(CLIMATE).state == "off"
    world.calls.clear()

    if how == "disable":
        await coordinator.async_set_enabled(False)
    else:
        assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert SAFE_WRITE not in world.climate_calls()
    assert hass.states.get(CLIMATE).state == "off"


# --- Task 19b: zone window sensors pause only their own zone ---


async def zone_sensor_home(
    hass: HomeAssistant,
    world: World,
    hass_storage: dict,
    *,
    main_shadow: bool = False,
    **options: Any,
) -> tuple[HomeCoordinator, ZoneRuntime, ZoneRuntime]:
    """Main has its own window sensor (off); Upstairs has none. Both controlled."""
    world.climate(CLIMATE_2)
    hass.states.async_set(WINDOW, "off")
    entry = make_entry(
        hass,
        [zone_data(window_sensors=[WINDOW]), zone_data("Upstairs", CLIMATE_2)],
        notify_script=SCRIPT,
        people=[PERSON],
        **options,
    )
    store_zone(hass_storage, entry, "Main", shadow=main_shadow)
    store_zone(hass_storage, entry, "Upstairs", shadow=False)
    coordinator = await setup(hass, entry)
    await settle_debouncer(hass)
    world.calls.clear()
    return coordinator, zone_named(coordinator), zone_named(coordinator, "Upstairs")


async def set_sensor(hass: HomeAssistant, entity_id: str, state: str) -> None:
    """Change a window sensor; its change runs a cycle."""
    hass.states.async_set(entity_id, state)
    await hass.async_block_till_done()
    await settle_debouncer(hass)


async def test_zone_sensor_pauses_only_its_own_zone_and_resumes_it(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)

    await set_sensor(hass, WINDOW, "on")

    assert world.climate_calls(CLIMATE) == [OFF_WRITE]
    assert world.climate_calls(CLIMATE_2) == []
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    assert coordinator.windows.state == STATE_CLOSED
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    assert main.status is ZoneStatus.WINDOWS_OPEN
    assert upstairs.status is not ZoneStatus.WINDOWS_OPEN
    assert zone_counting(main, True, coordinator._home_open()) is False
    assert zone_counting(upstairs, True, coordinator._home_open()) is True
    world.calls.clear()

    await set_sensor(hass, WINDOW, "off")

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert OFF_WRITE not in world.climate_calls(CLIMATE)
    assert coordinator.windows.prev_modes == {}
    assert main.status is not ZoneStatus.WINDOWS_OPEN
    assert world.climate_calls(CLIMATE_2) == []


async def test_zone_sensor_alone_is_not_sensors_mode(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    assert coordinator.sensors_mode is False

    await coordinator.async_set_windows_open(True)  # the buttons and switch still work

    assert coordinator.windows.state == STATE_OPEN
    assert world.climate_calls(CLIMATE) == [OFF_WRITE]
    assert world.climate_calls(CLIMATE_2) == [OFF_WRITE]


async def test_home_sensors_still_drive_sensors_mode(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    hass.states.async_set(HOME_WINDOW, "off")
    coordinator, main, upstairs = await zone_sensor_home(
        hass, world, hass_storage, home_window_sensors=[HOME_WINDOW]
    )
    assert coordinator.sensors_mode is True

    await set_sensor(hass, HOME_WINDOW, "on")

    assert coordinator.windows.state == STATE_OPEN
    assert world.climate_calls(CLIMATE) == [OFF_WRITE]
    assert world.climate_calls(CLIMATE_2) == [OFF_WRITE]
    world.calls.clear()

    await set_sensor(hass, HOME_WINDOW, "off")

    assert coordinator.windows.state == STATE_CLOSED
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}


async def test_zone_sensor_on_through_a_home_open_and_close_stays_paused(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    await set_sensor(hass, WINDOW, "on")
    await coordinator.async_window_user_action("OPENED")
    assert world.climate_calls(CLIMATE) == [OFF_WRITE]  # paused once
    assert hass.states.get(CLIMATE_2).state == "off"
    world.calls.clear()

    await coordinator.async_window_user_action("CLOSED")

    assert world.climate_calls(CLIMATE) == []
    assert hass.states.get(CLIMATE).state == "off"
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    await tick(hass, freezer)
    assert world.climate_calls(CLIMATE) == []
    assert main.status is ZoneStatus.WINDOWS_OPEN

    await set_sensor(hass, WINDOW, "off")

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}


async def test_zone_sensor_closing_while_the_home_is_open_waits_for_the_home(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    await set_sensor(hass, WINDOW, "on")
    await coordinator.async_window_user_action("OPENED")
    world.calls.clear()

    await set_sensor(hass, WINDOW, "off")  # the home is still open

    assert world.calls == []
    assert hass.states.get(CLIMATE).state == "off"
    assert main.status is ZoneStatus.WINDOWS_OPEN

    await coordinator.async_window_user_action("CLOSED")

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert hass.states.get(CLIMATE_2).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}


async def test_failed_zone_sensor_off_is_retried_on_the_next_cycle(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)

    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError("test failure")

    hass.services.async_register("climate", "set_hvac_mode", fail)
    await set_sensor(hass, WINDOW, "on")
    assert write_issue(hass, main) is not None
    assert coordinator.windows.prev_modes == {}
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert main.status is ZoneStatus.WINDOWS_OPEN

    hass.services.async_register("climate", "set_hvac_mode", world._climate)
    await tick(hass, freezer)

    assert world.climate_calls(CLIMATE) == [OFF_WRITE]
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    assert world.climate_calls(CLIMATE_2) == []


async def test_disable_keeps_a_zone_paused_by_its_own_sensor_off(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    await set_sensor(hass, WINDOW, "on")
    world.calls.clear()

    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()

    assert world.climate_calls(CLIMATE) == []
    assert hass.states.get(CLIMATE).state == "off"
    assert SAFE_WRITE in world.climate_calls(CLIMATE_2)


async def test_shadow_off_pauses_a_zone_whose_own_sensor_is_on(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(
        hass, world, hass_storage, main_shadow=True
    )
    await set_sensor(hass, WINDOW, "on")
    assert world.climate_calls(CLIMATE) == []  # shadow: no device calls
    assert coordinator.windows.prev_modes == {}

    await main.async_set_shadow(False)
    await hass.async_block_till_done()

    assert world.climate_calls(CLIMATE) == [OFF_WRITE]
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}


async def test_zone_sensor_close_on_regain_does_not_pause_then_resume(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    await set_sensor(hass, WINDOW, "on")  # opened out of control: nothing paused
    assert coordinator.windows.prev_modes == {}
    world.calls.clear()

    # Back in control in the same cycle that first sees the sensor closed.
    async with coordinator._lock:  # the refresh waits until both have changed
        hass.states.async_set(WINDOW, "off")
        hass.states.async_set(HANDS_OFF, "off")
    await hass.async_block_till_done()
    await settle_debouncer(hass)

    assert OFF_WRITE not in world.climate_calls(CLIMATE)
    assert coordinator.windows.prev_modes == {}


# --- Task 19b fix round 1 ---


async def test_reload_with_the_zone_sensor_unavailable_keeps_the_zone_off(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, _ = await zone_sensor_home(hass, world, hass_storage)
    entry = coordinator.config_entry
    await set_sensor(hass, WINDOW, "on")
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(WINDOW, "unavailable")  # not reporting yet at start
    world.calls.clear()

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    main = zone_named(coordinator)

    assert world.climate_calls(CLIMATE) == []
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}
    assert main.status is ZoneStatus.WINDOWS_OPEN

    await settle_debouncer(hass)
    await set_sensor(hass, WINDOW, "off")  # it reports: closed

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}


async def test_zone_sensor_unavailable_for_30_minutes_resumes_with_a_warning(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
) -> None:
    coordinator, main, _ = await zone_sensor_home(hass, world, hass_storage)
    await set_sensor(hass, WINDOW, "on")
    await set_sensor(hass, WINDOW, "unavailable")  # the hold's clock starts
    world.calls.clear()

    await tick(hass, freezer)  # 15 minutes: still held
    assert world.climate_calls(CLIMATE) == []
    assert hass.states.get(CLIMATE).state == "off"
    assert main.status is ZoneStatus.WINDOWS_OPEN
    assert not [r for r in caplog.records if "not been reporting" in r.getMessage()]

    await tick(hass, freezer)  # 30 minutes: counts as closed

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "not been reporting" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert "Main" in warnings[0]


async def test_unavailable_zone_sensor_without_a_stored_mode_does_not_pause(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    coordinator, main, _ = await zone_sensor_home(hass, world, hass_storage)

    await set_sensor(hass, WINDOW, "unavailable")
    await tick(hass, freezer)

    assert OFF_WRITE not in world.climate_calls(CLIMATE)
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}
    assert main.status is not ZoneStatus.WINDOWS_OPEN


@pytest.mark.parametrize("sensor", ["zone", "home"])
async def test_release_skips_a_window_that_just_opened(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    sensor: str,
) -> None:
    hass.states.async_set(HOME_WINDOW, "off")
    coordinator, main, _ = await zone_sensor_home(
        hass, world, hass_storage, home_window_sensors=[HOME_WINDOW]
    )

    # The sensor opens and the home is disabled before the next cycle runs.
    with patch.object(coordinator, "async_request_refresh", AsyncMock()):
        hass.states.async_set(WINDOW if sensor == "zone" else HOME_WINDOW, "on")
        await hass.async_block_till_done()
        assert main.status is not ZoneStatus.WINDOWS_OPEN
        await coordinator.async_set_enabled(False)
        await hass.async_block_till_done()

    assert world.climate_calls(CLIMATE) == []
    if sensor == "zone":
        assert SAFE_WRITE in world.climate_calls(CLIMATE_2)
    else:
        assert world.climate_calls(CLIMATE_2) == []


# --- final review I3: out of control while paused for the windows ---

RESUME_WRITE = ("climate.set_hvac_mode", {"hvac_mode": "heat_cool"})


async def test_disabled_close_restores_the_mode_and_writes_the_safe_band_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()
    assert hass.states.get(CLIMATE).state == "off"
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")

    assert world.climate_calls() == [RESUME_WRITE, SAFE_WRITE]
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}
    for _ in range(3):
        await tick(hass, freezer)
    assert world.climate_calls() == [RESUME_WRITE, SAFE_WRITE]  # nothing more


async def test_disabled_auto_clear_restores_the_mode_and_writes_the_safe_band(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    freezer.move_to(datetime(2026, 7, 15, 22, 0, tzinfo=TZ))
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()
    world.calls.clear()

    for _ in range(6):  # to 23:30
        await tick(hass, freezer)

    assert coordinator.windows.state == STATE_CLOSED
    asleep_safe = (  # the sleep hours' limits (67-78 F)
        "climate.set_temperature",
        {"hvac_mode": "heat_cool", "target_temp_low": 68.5, "target_temp_high": 76.5},
    )
    assert world.climate_calls() == [RESUME_WRITE, asleep_safe]
    assert coordinator.windows.prev_modes == {}


async def test_disabled_zone_sensor_close_restores_its_mode_and_safe_band(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    await set_sensor(hass, WINDOW, "on")
    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()
    world.calls.clear()

    await set_sensor(hass, WINDOW, "off")

    assert world.climate_calls(CLIMATE) == [RESUME_WRITE, SAFE_WRITE]
    assert world.climate_calls(CLIMATE_2) == []
    assert coordinator.windows.prev_modes == {}


async def test_hands_off_close_keeps_the_mode_until_control_returns(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    world.calls.clear()

    await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")
    await settle_debouncer(hass)

    assert world.calls == []
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}

    hass.states.async_set(HANDS_OFF, "off")  # control returns: the normal path
    await hass.async_block_till_done()

    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert coordinator.windows.prev_modes == {}
    assert zone.status is not ZoneStatus.WINDOWS_OPEN


@pytest.mark.parametrize("how", ["unload", "remove"])
async def test_leaving_a_zone_paused_whose_window_closed_restores_it(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict, how: str
) -> None:
    coordinator, main, upstairs = await zone_sensor_home(hass, world, hass_storage)
    entry = coordinator.config_entry
    await set_sensor(hass, WINDOW, "on")
    assert coordinator.windows.prev_modes == {main.zone_id: "heat_cool"}

    # The sensor closes and the entry goes before the next cycle runs.
    with patch.object(coordinator, "async_request_refresh", AsyncMock()):
        hass.states.async_set(WINDOW, "off")
        await hass.async_block_till_done()
        world.calls.clear()
        if how == "unload":
            assert await hass.config_entries.async_unload(entry.entry_id)
        else:
            assert await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()

    assert world.climate_calls(CLIMATE) == [RESUME_WRITE, SAFE_WRITE]
    assert hass.states.get(CLIMATE).state == "heat_cool"
    assert SAFE_WRITE in world.climate_calls(CLIMATE_2)


@pytest.mark.parametrize("how", ["unload", "remove"])
async def test_leaving_while_the_windows_are_open_keeps_the_zone_off_and_warns(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    caplog: pytest.LogCaptureFixture,
    how: str,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    world.calls.clear()

    if how == "unload":
        assert await hass.config_entries.async_unload(entry.entry_id)
    else:
        assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert world.calls == []
    assert hass.states.get(CLIMATE).state == "off"
    warnings = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "windows" in r.getMessage()
    ]
    assert len(warnings) == 1
    assert "Main" in warnings[0]


async def test_unload_while_hands_off_writes_nothing(
    hass: HomeAssistant, world: World, inbox: Inbox, advice: Advice, hass_storage: dict
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on")
    await hass.async_block_till_done()
    await settle_debouncer(hass)
    await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")
    world.calls.clear()

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert world.calls == []
    assert hass.states.get(CLIMATE).state == "off"
    stored = hass_storage[f"comfort_optimizer.{entry.entry_id}.home"]["data"]["windows"]
    assert stored["prev_modes"] == {zone.zone_id: "heat_cool"}


# --- final review M3: no window notices while disabled ---


async def test_disabled_sends_no_window_notices(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    advice.favorable = True
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    inbox.script.clear()
    await coordinator.async_set_enabled(False)
    await hass.async_block_till_done()

    await tick(hass, freezer)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")  # the machine still follows
    advice.favorable = False
    advice.close = NEAR_LIMIT
    for _ in range(4):
        await tick(hass, freezer)

    assert inbox.script == []
    assert coordinator.windows.state == STATE_OPEN


async def test_hands_off_still_sends_window_notices(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
) -> None:
    hass.states.async_set(HANDS_OFF, "on")
    advice.favorable = True
    entry = script_entry(hass, hass_storage)
    await setup(hass, entry)

    await tick(hass, freezer)

    assert [title for title, _, _ in inbox.notices()] == [OPEN_TITLE]


# --- final fix wave, concern 1: regain while open re-pauses a zone with a stored mode ---


async def hands_off(hass: HomeAssistant, on: bool) -> None:
    await settle_debouncer(hass)
    hass.states.async_set(HANDS_OFF, "on" if on else "off")
    await hass.async_block_till_done()
    await settle_debouncer(hass)


@pytest.mark.parametrize("close_between", [False, True])
async def test_regain_while_open_turns_off_a_zone_turned_on_by_hand(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    close_between: bool,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}
    await hands_off(hass, True)
    if close_between:
        await tap(hass, f"COMFORT_OPT_CLOSED_{entry.entry_id}")  # kept while hands-off
        await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    world.climate(state="cool")  # turned on by hand while hands-off
    await hass.async_block_till_done()
    world.calls.clear()

    await hands_off(hass, False)  # control returns, the windows still open

    assert world.climate_calls()[0] == OFF_WRITE
    assert hass.states.get(CLIMATE).state == "off"
    assert coordinator.windows.prev_modes == {zone.zone_id: "heat_cool"}  # the original

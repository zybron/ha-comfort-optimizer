"""Tests for the Window suggestions and per-zone Comfort alerts switches."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.comfort_optimizer import coordinator as coordinator_module
from custom_components.comfort_optimizer.core.windows import NOTIFY_FORGOTTEN, NOTIFY_OPEN, STATE_OPEN, notify_close
from custom_components.comfort_optimizer.live import async_set_home_flags, async_set_zone_flags
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE_2,
    HANDS_OFF,
    OFF_WRITE,
    TZ,
    World,
    setup,
    zone_data,
    zone_named,
)
from tests.test_windows_flow import SCRIPT, Advice, Inbox, make_entry, script_entry, tap, tick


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
        lambda *args: (state.favorable, "cool" if state.favorable else "outdoor air would not help"),
    )
    monkeypatch.setattr(coordinator_module, "close_reason", lambda *args: state.close)
    return state


@pytest.fixture
def reload_mock(hass: HomeAssistant):
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as mock:
        yield mock


def switch_id(hass: HomeAssistant, entry, key: str, zone_id: str | None = None) -> str:
    scope = "home" if zone_id is None else zone_id
    found = er.async_get(hass).async_get_entity_id(
        "switch", "comfort_optimizer", f"{entry.entry_id}_{scope}_{key}"
    )
    assert found is not None, (key, zone_id)
    return found


async def test_window_suggestions_off_sends_nothing_but_machine_runs(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
    advice: Advice,
    hass_storage: dict,
    reload_mock: AsyncMock,
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    eid = switch_id(hass, entry, "window_suggestions")
    assert hass.states.get(eid).state == "on"

    # With the switch on, the notice goes out (so its absence below means something).
    await coordinator.notifier.async_window_action(NOTIFY_OPEN, None)
    assert len(inbox.script) == 1
    inbox.script.clear()

    await hass.services.async_call("switch", "turn_off", {"entity_id": eid}, blocking=True)
    assert hass.states.get(eid).state == "off"
    assert entry.options["window_suggestions"] is False

    advice.favorable = True
    await tick(hass, freezer)
    await tick(hass, freezer)
    assert inbox.script == []

    # The machine and the HVAC pause still work.
    world.calls.clear()
    await tap(hass, f"COMFORT_OPT_OPENED_{entry.entry_id}")
    assert coordinator.windows.state == STATE_OPEN
    assert world.climate_calls() == [OFF_WRITE]

    # Turned on again, the notices come back (the open notice, here).
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
    assert hass.states.get(eid).state == "on"
    await coordinator.notifier.async_window_action(NOTIFY_OPEN, None)
    assert len(inbox.script) == 1
    reload_mock.assert_not_called()


@pytest.mark.parametrize(
    "action",
    [NOTIFY_OPEN, notify_close(0), notify_close(1), notify_close(2), NOTIFY_FORGOTTEN],
)
async def test_window_suggestions_covers_every_window_notice(
    hass: HomeAssistant, world: World, inbox: Inbox, hass_storage: dict, action
) -> None:
    entry = script_entry(hass, hass_storage)
    coordinator = await setup(hass, entry)
    eid = switch_id(hass, entry, "window_suggestions")

    await coordinator.notifier.async_window_action(action, "reason")
    assert len(inbox.script) == 1

    await hass.services.async_call("switch", "turn_off", {"entity_id": eid}, blocking=True)
    await coordinator.notifier.async_window_action(action, "reason")
    assert len(inbox.script) == 1

    await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
    await coordinator.notifier.async_window_action(action, "reason")
    assert len(inbox.script) == 2


async def test_comfort_alerts_off_for_one_zone_only(
    hass: HomeAssistant,
    world: World,
    inbox: Inbox,
    hass_storage: dict,
    reload_mock: AsyncMock,
) -> None:
    entry = make_entry(
        hass,
        [zone_data("Main"), zone_data("Other", climate=CLIMATE_2)],
        notify_script=SCRIPT,
        people=["person.test"],
    )
    coordinator = await setup(hass, entry)
    main, other = zone_named(coordinator, "Main"), zone_named(coordinator, "Other")
    main.t_in = other.t_in = 80.0
    eid = switch_id(hass, entry, "comfort_alerts", main.zone_id)
    assert hass.states.get(eid).state == "on"

    await hass.services.async_call("switch", "turn_off", {"entity_id": eid}, blocking=True)
    assert hass.states.get(eid).state == "off"
    other_eid = switch_id(hass, entry, "comfort_alerts", other.zone_id)
    assert hass.states.get(other_eid).state == "on"

    await coordinator._async_alert(main)
    assert inbox.script == []
    await coordinator._async_alert(other)
    assert len(inbox.script) == 1
    assert "Other" in inbox.script[0]["variables"]["message"]

    await hass.services.async_call("switch", "turn_on", {"entity_id": eid}, blocking=True)
    await coordinator._async_alert(main)
    assert len(inbox.script) == 2
    reload_mock.assert_not_called()


async def test_comfort_alert_ignores_quiet_hours(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    world: World,
    inbox: Inbox,
) -> None:
    entry = make_entry(
        hass, [zone_data()], notify_script=SCRIPT, people=["person.test"],
        quiet_start="22:00:00", quiet_end="07:00:00",
    )
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    zone.t_in = 80.0
    freezer.move_to(AFTERNOON.replace(hour=23, tzinfo=TZ))
    await coordinator._async_alert(zone)
    assert len(inbox.script) == 1
    assert inbox.script[0]["variables"]["title"] == "Comfort alert"


async def test_switch_change_does_not_reload(
    hass: HomeAssistant, world: World, hass_storage: dict, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone_id = next(iter(entry.subentries))
    await async_set_home_flags(hass, entry, {"window_suggestions": False, "bogus": True})
    await async_set_zone_flags(hass, entry, zone_id, {"comfort_alerts": False, "bogus": True})
    await hass.async_block_till_done()
    reload_mock.assert_not_called()
    assert coordinator.skip_reload == 0
    assert entry.options["window_suggestions"] is False
    assert "bogus" not in entry.options
    assert entry.subentries[zone_id].data["comfort_alerts"] is False
    assert "bogus" not in entry.subentries[zone_id].data
    # Applied in place: the running objects read the new values.
    assert coordinator.home_cfg["window_suggestions"] is False
    assert zone_named(coordinator).cfg["comfort_alerts"] is False
    # Writing the same value again fires no listener and leaves no stale mark.
    await async_set_home_flags(hass, entry, {"window_suggestions": False})
    assert coordinator.skip_reload == 0

"""Tests for the dashboard websocket commands (websocket.py)."""

from __future__ import annotations

from datetime import time
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import async_capture_events

from custom_components.comfort_optimizer.const import CONF_CLIMATE, CONF_NAME
from custom_components.comfort_optimizer.validation import zone_defaults
from custom_components.comfort_optimizer.websocket import async_fire_pending_refresh
from tests.test_coordinator import (
    AFTERNOON,
    CLIMATE_2,
    HANDS_OFF,
    World,
    make_entry,
    setup,
    zone_data,
    zone_named,
)

ENTRY_ADD = {
    CONF_NAME: "Upstairs",
    CONF_CLIMATE: CLIMATE_2,
    "rated_kw": 3.0,
}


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
def reload_mock(hass: HomeAssistant):
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as mock:
        yield mock


async def _call(client, command: str, **fields: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"comfort_optimizer/{command}", **fields})
    return await client.receive_json()


async def test_get_lists_zones_and_entity_ids(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)

    response = await _call(client, "get")

    assert response["success"]
    [home] = response["result"]["entries"]
    assert home["entry_id"] == entry.entry_id
    assert home["unit"] == "°F"
    assert home["home"]["max_temp"] == entry.options["max_temp"]
    assert home["home_device_id"] is not None
    assert home["home_entities"]["enabled"] == "switch.comfort_optimizer_enabled"
    assert "saved_today" in home["home_entities"]
    [zone_info] = home["zones"]
    assert zone_info["zone_id"] == zone.zone_id
    assert zone_info["title"] == "Main"
    assert zone_info["data"][CONF_CLIMATE] == "climate.test_main"
    assert zone_info["effective"]["max_temp"] == coordinator.settings.max_temp
    assert zone_info["effective"]["quiet_start"] == "22:00:00"
    assert zone_info["device_id"] is not None
    entities = zone_info["entities"]
    for key in (
        "status",
        "reason",
        "target_low",
        "target_high",
        "shadow_mode",
        "model_error",
        "cost_today",
        "saved_today",
        "minutes_outside_today",
        "reset_overrides",
        "relearn_baseline",
        "max_temp",
        "sleep_start",
    ):
        assert key in entities, key
    assert entities["status"].startswith("sensor.")

    only = await _call(client, "get", entry_id="nope")
    assert not only["success"]
    assert only["error"]["code"] == "not_found"


async def test_get_gives_the_new_zone_defaults(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    """The add-zone sheet starts from the same defaults as the zone dialog."""
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    response = await _call(client, "get")

    [home] = response["result"]["entries"]
    expected = zone_defaults("°F")
    del expected["overrides"]
    assert home["zone_defaults"] == expected
    assert home["zone_defaults"]["min_gap"] == 2.0
    assert home["zone_defaults"]["temp_combine"] == "mean"


async def test_get_allowed_for_non_admin(
    hass: HomeAssistant, world: World, hass_ws_client, hass_read_only_access_token
) -> None:
    await setup(hass, make_entry(hass, [zone_data()]))
    client = await hass_ws_client(hass, hass_read_only_access_token)

    assert (await _call(client, "get"))["success"]


async def test_update_home_rejected_for_non_admin(
    hass: HomeAssistant,
    world: World,
    reload_mock: AsyncMock,
    hass_ws_client,
    hass_read_only_access_token,
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    before = entry.options["max_temp"]

    response = await _call(
        client, "update_home", entry_id=entry.entry_id, values={"max_temp": 75}
    )

    assert not response["success"]
    assert response["error"]["code"] == "unauthorized"
    assert entry.options["max_temp"] == before
    for command, fields in (
        ("add_zone", {"data": ENTRY_ADD}),
        ("update_zone", {"zone_id": "x", "data": {"max_temp": 70}}),
        ("remove_zone", {"zone_id": "x"}),
    ):
        response = await _call(client, command, entry_id=entry.entry_id, **fields)
        assert response["error"]["code"] == "unauthorized"


async def test_add_zone_duplicate_name_same_error_as_flow(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    response = await _call(
        client, "add_zone", entry_id=entry.entry_id, data={**ENTRY_ADD, CONF_NAME: " main "}
    )

    assert not response["success"]
    assert response["error"]["code"] == "invalid"
    # The key the zone dialog shows for the same mistake.
    assert response["error"]["message"] == "name_taken"
    assert len(entry.subentries) == 1
    assert not events

    # A distinct name is added with the dialog's defaults. The dashboard is
    # told once the reload has created the zone's entities (not before).
    at_event: list[set[str]] = []

    def _on_event(event) -> None:
        at_event.append(
            {
                item.unique_id
                for item in er.async_entries_for_config_entry(
                    er.async_get(hass), entry.entry_id
                )
            }
        )

    hass.bus.async_listen("lovelace_updated", _on_event)
    response = await _call(client, "add_zone", entry_id=entry.entry_id, data=ENTRY_ADD)
    assert response["success"], response
    zone_id = response["result"]["zone_id"]
    await hass.async_block_till_done()
    assert len(at_event) == 1
    assert any(uid.startswith(f"{entry.entry_id}_{zone_id}_") for uid in at_event[0])
    got = (await _call(client, "get"))["result"]["entries"][0]["zones"]
    assert next(z for z in got if z["zone_id"] == zone_id)["entities"]
    assert entry.subentries[zone_id].data[CONF_CLIMATE] == CLIMATE_2
    assert entry.subentries[zone_id].data["min_gap"] == 2.0
    assert len(events) == 1
    assert events[0].data == {"url_path": None}


async def test_update_home_invalidating_override_rejected(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data(overrides={"min_temp_awake": 74.0})])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    before = dict(entry.options)

    # The zone's own minimum of 74 would be above this home maximum.
    response = await _call(
        client, "update_home", entry_id=entry.entry_id, values={"max_temp": 73.0}
    )

    assert not response["success"]
    assert response["error"]["code"] == "invalid"
    assert response["error"]["message"] == "zone_overrides_invalid"
    assert response["error"]["translation_placeholders"] == {"zone": "Main"}
    assert dict(entry.options) == before

    # A structural key is checked with the dialog's rules too.
    response = await _call(
        client,
        "update_home",
        entry_id=entry.entry_id,
        values={"weather": "weather.nowhere"},
    )
    assert response["error"]["message"] == "entity_not_found"
    reload_mock.assert_not_called()


async def test_update_zone_comfort_only_no_reload(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    response = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"max_temp": 75.5},
    )
    await hass.async_block_till_done()

    assert response["success"], response
    reload_mock.assert_not_called()
    assert zone.settings.max_temp == 75.5
    assert entry.subentries[zone.zone_id].data["overrides"]["max_temp"] == 75.5
    assert not events

    # None clears the override again.
    response = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"max_temp": None},
    )
    await hass.async_block_till_done()
    assert response["success"], response
    assert zone.settings.max_temp == coordinator.settings.max_temp
    reload_mock.assert_not_called()


async def test_remove_zone_fires_lovelace_updated(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data(), zone_data("Upstairs", CLIMATE_2)])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator, "Upstairs")
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    missing = await _call(client, "remove_zone", entry_id=entry.entry_id, zone_id="nope")
    assert missing["error"]["code"] == "not_found"
    assert not events

    response = await _call(
        client, "remove_zone", entry_id=entry.entry_id, zone_id=zone.zone_id
    )
    await hass.async_block_till_done()

    assert response["success"], response
    assert zone.zone_id not in entry.subentries
    assert len(events) == 1
    assert events[0].data == {"url_path": None}


async def test_update_home_structural_reloads_and_fires_event(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    old = await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")
    assert not events  # an ordinary startup fires nothing

    response = await _call(
        client,
        "update_home",
        entry_id=entry.entry_id,
        values={"flat_price": 0.2, "max_temp": 79.0, "outdoor_temp": ""},
    )
    await hass.async_block_till_done()

    assert response["success"], response
    assert entry.options["flat_price"] == 0.2
    assert entry.options["max_temp"] == 79.0
    assert entry.options["outdoor_temp"] is None
    assert len(events) == 1
    assert entry.runtime_data is not old  # reloaded

    # A change that changes nothing reloads nothing and leaves no pending
    # refresh behind to fire on a later, unrelated reload.
    await _call(client, "update_home", entry_id=entry.entry_id, values={"flat_price": 0.2})
    await hass.async_block_till_done()
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_update_zone_structural_reloads_and_validates(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    bad = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"climate": "climate.missing"},
    )
    assert bad["error"]["message"] == "entity_not_found"
    assert not events

    response = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"name": "Den", "climate": CLIMATE_2, "max_temp": 77.0},
    )
    await hass.async_block_till_done()

    assert response["success"], response
    subentry = entry.subentries[zone.zone_id]
    assert subentry.title == "Den"
    assert subentry.data["climate"] == CLIMATE_2
    assert subentry.data["overrides"]["max_temp"] == 77.0
    assert len(events) == 1


async def test_update_zone_structural_fires_after_reload(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    old = await setup(hass, entry)
    zone = zone_named(old)
    client = await hass_ws_client(hass)
    seen: list[tuple[bool, set[str]]] = []

    def _on_event(event) -> None:
        # At the event the home is already running again, with its entities.
        seen.append(
            (
                entry.runtime_data is not old,
                {
                    item.unique_id
                    for item in er.async_entries_for_config_entry(
                        er.async_get(hass), entry.entry_id
                    )
                },
            )
        )

    hass.bus.async_listen("lovelace_updated", _on_event)
    response = await _call(
        client, "update_zone", entry_id=entry.entry_id, zone_id=zone.zone_id,
        data={"bedroom": True},
    )
    assert response["success"]
    await hass.async_block_till_done()

    assert len(seen) == 1
    reloaded, unique_ids = seen[0]
    assert reloaded
    assert any(uid.startswith(f"{entry.entry_id}_{zone.zone_id}_") for uid in unique_ids)


async def test_update_zone_time_comfort_value(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)

    response = await _call(
        client, "update_zone", entry_id=entry.entry_id, zone_id=zone.zone_id,
        data={"sleep_start": "21:15"},
    )
    await hass.async_block_till_done()

    assert response["success"], response
    assert entry.subentries[zone.zone_id].data["overrides"]["sleep_start"] == "21:15:00"
    assert zone.settings.sleep_start == time(21, 15)
    reload_mock.assert_not_called()
    got = (await _call(client, "get"))["result"]["entries"][0]["zones"][0]
    assert got["effective"]["sleep_start"] == "21:15:00"


async def test_update_home_comfort_only_live(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    response = await _call(
        client, "update_home", entry_id=entry.entry_id,
        values={"max_temp": 79.5, "quiet_start": "21:30", "window_suggestions": False},
    )
    await hass.async_block_till_done()

    assert response["success"], response
    reload_mock.assert_not_called()
    assert entry.options["max_temp"] == 79.5
    assert entry.options["quiet_start"] == "21:30:00"
    assert entry.options["window_suggestions"] is False
    assert coordinator.settings.max_temp == 79.5
    assert not events


async def test_update_home_structural_with_invalidating_override(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data(overrides={"min_temp_awake": 74.0})])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")
    before = dict(entry.options)

    response = await _call(
        client, "update_home", entry_id=entry.entry_id,
        values={"flat_price": 0.3, "max_temp": 73.0},
    )
    await hass.async_block_till_done()

    assert response["error"]["message"] == "zone_overrides_invalid"
    assert dict(entry.options) == before
    assert not events


async def test_add_zone_validation_failure_changes_nothing(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    response = await _call(
        client, "add_zone", entry_id=entry.entry_id,
        data={**ENTRY_ADD, CONF_CLIMATE: "climate.missing"},
    )
    await hass.async_block_till_done()

    assert response["error"]["message"] == "entity_not_found"
    assert len(entry.subentries) == 1
    assert not events


async def test_get_hides_notification_targets_from_non_admin(
    hass: HomeAssistant, world: World, hass_ws_client, hass_read_only_access_token
) -> None:
    entry = make_entry(
        hass,
        [zone_data(people=["person.b"], hands_off=["switch.z"], notify_script="script.z")],
        people=["person.a"],
        notify_services=["notify.x"],
    )
    await setup(hass, entry)
    admin = await hass_ws_client(hass)
    other = await hass_ws_client(hass, hass_read_only_access_token)

    full = (await _call(admin, "get"))["result"]["entries"][0]
    limited = (await _call(other, "get"))["result"]["entries"][0]

    for key in ("people", "notify_services", "notify_script", "hands_off"):
        assert key in full["home"]
        assert key not in limited["home"]
    assert limited["home"]["max_temp"] == full["home"]["max_temp"]
    assert limited["zones"][0]["data"]["climate"] == "climate.test_main"
    for key in ("people", "hands_off", "notify_script"):
        assert key in full["zones"][0]["data"]
        assert key not in limited["zones"][0]["data"]


async def test_get_survives_invalid_entry_settings(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    with patch(
        "custom_components.comfort_optimizer.websocket.home_settings",
        side_effect=ValueError("bad"),
    ):
        response = await _call(client, "get")

    assert response["success"]
    [listed] = response["result"]["entries"]
    assert listed["entry_id"] == entry.entry_id
    assert listed["error"] == "comfort_invalid"


async def test_update_home_no_partial_write(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)
    before = dict(entry.options)

    response = await _call(
        client, "update_home", entry_id=entry.entry_id,
        values={"max_temp": 79.0, "window_suggestions": "maybe"},
    )
    assert response["error"]["code"] == "invalid_format"
    assert dict(entry.options) == before

    response = await _call(
        client, "update_zone", entry_id=entry.entry_id, zone_id=zone.zone_id,
        data={"max_temp": 75.0, "comfort_alerts": "maybe"},
    )
    assert response["error"]["code"] == "invalid_format"
    assert not entry.subentries[zone.zone_id].data["overrides"]


async def test_noop_write_keeps_earlier_pending_refresh(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    # A: a real change whose reload has not finished (the reload is stubbed).
    await _call(client, "update_home", entry_id=entry.entry_id, values={"flat_price": 0.4})
    # B: changes nothing.
    response = await _call(
        client, "update_home", entry_id=entry.entry_id, values={"flat_price": 0.4}
    )
    assert response["success"]
    assert not events

    # The reload of A now finishes its setup: the refresh still fires, once.
    async_fire_pending_refresh(hass, entry.entry_id)
    async_fire_pending_refresh(hass, entry.entry_id)
    await hass.async_block_till_done()
    assert len(events) == 1


async def test_structural_write_refused_while_not_loaded(
    hass: HomeAssistant, world: World, hass_ws_client
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    before = dict(entry.options)

    for command, fields in (
        ("update_home", {"values": {"flat_price": 0.9}}),
        ("add_zone", {"data": ENTRY_ADD}),
        ("update_zone", {"zone_id": zone.zone_id, "data": {"bedroom": True}}),
        ("remove_zone", {"zone_id": zone.zone_id}),
    ):
        response = await _call(client, command, entry_id=entry.entry_id, **fields)
        assert response["error"]["message"] == "not_loaded", command
    assert dict(entry.options) == before
    assert len(entry.subentries) == 1

    # The next ordinary setup fires nothing.
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not events


async def test_refresh_fires_once_per_dashboard(hass: HomeAssistant) -> None:
    """The frontend reacts only to the event of its own dashboard (None: default)."""
    from types import SimpleNamespace

    from homeassistant.components.lovelace.const import DOMAIN as LOVELACE_DOMAIN

    from custom_components.comfort_optimizer.websocket import _mark_refresh

    events = async_capture_events(hass, "lovelace_updated")
    hass.data[LOVELACE_DOMAIN] = SimpleNamespace(
        dashboards={None: object(), "energy": object(), "home": object()}
    )

    _mark_refresh(hass, "abc")
    async_fire_pending_refresh(hass, "abc")
    await hass.async_block_till_done()

    assert sorted((e.data["url_path"] for e in events), key=str) == [
        None,
        "energy",
        "home",
    ]


# --- The dialogs' own value rules (validation.check_values) ---


@pytest.mark.parametrize(
    ("data", "field"),
    [
        ({"stale_min": 0}, "stale_min"),
        ({"recovery_min": 0}, "recovery_min"),
        ({"rated_kw": 0}, "rated_kw"),
        ({"unocc_delay_min": -1}, "unocc_delay_min"),
        ({"write_min_change": -0.5}, "write_min_change"),
        ({"stale_min": "soon"}, "stale_min"),
        ({"stale_min": True}, "stale_min"),
        ({"stale_min": None}, "stale_min"),
        ({"temp_combine": "bogus"}, "temp_combine"),
        ({"bedroom": "false"}, "bedroom"),
        ({"temp_sensors": "sensor.one"}, "temp_sensors"),
        ({"window_sensors": ["not an entity"]}, "window_sensors"),
        ({"name": 5}, "name"),
        ({"stale_min": 20, "max_temp": "hot"}, "max_temp"),
        ({"stale_min": 20, "sleep_start": "noon-ish"}, "sleep_start"),
        ({"power_sensor": "light.kitchen"}, "power_sensor"),
    ],
)
async def test_update_zone_refuses_what_the_dialog_refuses(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client, data, field
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    before = dict(entry.subentries[zone.zone_id].data)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

    response = await _call(
        client, "update_zone", entry_id=entry.entry_id, zone_id=zone.zone_id, data=data
    )

    assert not response["success"]
    assert response["error"]["message"] == "invalid_value"
    assert response["error"]["translation_placeholders"] == {"field": field}
    assert dict(entry.subentries[zone.zone_id].data) == before
    assert not events


async def test_update_zone_null_list_is_stored_as_empty_list(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data(temp_sensors=["sensor.one"])])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)

    response = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"temp_sensors": None},
    )

    assert response["success"], response
    assert entry.subentries[zone.zone_id].data["temp_sensors"] == []


async def test_add_zone_refuses_what_the_dialog_refuses(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    response = await _call(
        client,
        "add_zone",
        entry_id=entry.entry_id,
        data={**ENTRY_ADD, "stale_min": 0},
    )

    assert response["error"]["message"] == "invalid_value"
    assert response["error"]["translation_placeholders"] == {"field": "stale_min"}
    assert len(entry.subentries) == 1


@pytest.mark.parametrize(
    ("values", "field"),
    [
        ({"flat_price": -1}, "flat_price"),
        ({"flat_price": "cheap"}, "flat_price"),
        ({"price_mode": "bogus"}, "price_mode"),
        ({"notify_mode": "x"}, "notify_mode"),
        ({"people": "person.a"}, "people"),
        ({"hands_off": ["nope"]}, "hands_off"),
        ({"notify_services": ["notify.not_registered_anywhere"]}, "notify_services"),
        ({"weather": "light.kitchen"}, "weather"),
        ({"flat_price": 0.2, "max_temp": "hot"}, "max_temp"),
    ],
)
async def test_update_home_refuses_what_the_dialog_refuses(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client, values, field
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    before = dict(entry.options)
    client = await hass_ws_client(hass)

    response = await _call(
        client, "update_home", entry_id=entry.entry_id, values=values
    )

    assert response["error"]["message"] == "invalid_value"
    assert response["error"]["translation_placeholders"] == {"field": field}
    assert dict(entry.options) == before


async def test_structural_change_rejects_a_non_bool_switch(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    client = await hass_ws_client(hass)

    home = await _call(
        client,
        "update_home",
        entry_id=entry.entry_id,
        values={"flat_price": 0.3, "window_suggestions": "no"},
    )
    zone_response = await _call(
        client,
        "update_zone",
        entry_id=entry.entry_id,
        zone_id=zone.zone_id,
        data={"stale_min": 20, "comfort_alerts": 0},
    )

    assert home["error"]["code"] == "invalid_format"
    assert zone_response["error"]["code"] == "invalid_format"
    assert entry.options["flat_price"] != 0.3

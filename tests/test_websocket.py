"""Tests for the dashboard websocket commands (websocket.py)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import async_capture_events

from custom_components.comfort_optimizer.const import CONF_CLIMATE, CONF_NAME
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
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    world.climate(CLIMATE_2)
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)

    response = await _call(
        client, "add_zone", entry_id=entry.entry_id, data={**ENTRY_ADD, CONF_NAME: " main "}
    )

    assert not response["success"]
    assert response["error"]["code"] == "invalid"
    # The key the zone dialog shows for the same mistake.
    assert response["error"]["message"] == "name_taken"
    assert len(entry.subentries) == 1

    # A distinct name is added with the dialog's defaults.
    events = async_capture_events(hass, "lovelace_updated")
    response = await _call(client, "add_zone", entry_id=entry.entry_id, data=ENTRY_ADD)
    await hass.async_block_till_done()
    assert response["success"], response
    zone_id = response["result"]["zone_id"]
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
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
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
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    client = await hass_ws_client(hass)
    events = async_capture_events(hass, "lovelace_updated")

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
    reload_mock.assert_awaited_once()


async def test_update_zone_structural_reloads_and_validates(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock, hass_ws_client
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
    reload_mock.assert_awaited_once()

"""Tests for the dashboard bundle's static path and Lovelace resource (frontend.py)."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.comfort_optimizer.const import DOMAIN
from custom_components.comfort_optimizer.frontend import JS_PATH, URL_BASE
from tests.test_coordinator import (
    AFTERNOON,
    HANDS_OFF,
    World,
    make_entry,
    setup,
    zone_data,
)

VERSION = "0.1.4"
CURRENT_URL = f"{JS_PATH}?v={VERSION}"


@pytest.fixture(autouse=True)
async def home_clock(hass: HomeAssistant, freezer) -> None:
    await hass.config.async_set_time_zone("America/New_York")
    freezer.move_to(AFTERNOON)


@pytest.fixture
def world(hass: HomeAssistant) -> World:
    hass.states.async_set(HANDS_OFF, "off")
    return World(hass)


async def _lovelace(
    hass: HomeAssistant, config: dict[str, Any] | None = None, *, load: bool = True
) -> Any:
    assert await async_setup_component(hass, "lovelace", {"lovelace": config or {}})
    await hass.async_block_till_done()
    resources = hass.data[LOVELACE_DATA].resources
    if load and not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    return resources


def _urls(resources: Any) -> list[str]:
    return [item["url"] for item in resources.async_items()]


async def test_static_path_and_resource_registered(
    hass: HomeAssistant, world: World, hass_client
) -> None:
    # Not loaded yet: the integration loads the resources itself.
    resources = await _lovelace(hass, load=False)
    entry = make_entry(hass, [zone_data()])
    second = make_entry(hass, [zone_data()], unique_id="second")
    await setup(hass, entry)  # sets up every entry of the domain

    assert second.state is ConfigEntryState.LOADED
    assert _urls(resources) == [CURRENT_URL]
    [item] = resources.async_items()
    assert item["type"] == "module"

    response = await (await hass_client()).get(f"{URL_BASE}/comfort-optimizer.js")
    assert response.status == 200
    assert "ll-strategy-dashboard-comfort-optimizer" in await response.text()


async def test_resource_updated_on_version_change(
    hass: HomeAssistant, world: World
) -> None:
    resources = await _lovelace(hass)
    old = await resources.async_create_item(
        {"res_type": "module", "url": f"{JS_PATH}?v=0.0.1"}
    )
    other = await resources.async_create_item(
        {"res_type": "module", "url": "/local/other.js"}
    )

    await setup(hass, make_entry(hass, [zone_data()]))

    urls = {item["id"]: item["url"] for item in resources.async_items()}
    assert urls == {old["id"]: CURRENT_URL, other["id"]: "/local/other.js"}


async def test_yaml_mode_logs_resource_line(
    hass: HomeAssistant, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    resources = await _lovelace(hass, {"mode": "yaml", "resources": []})
    caplog.set_level(logging.WARNING)

    await setup(hass, make_entry(hass, [zone_data()]))

    assert _urls(resources) == []
    assert f'- url: "{CURRENT_URL}"' in caplog.text
    assert "type: module" in caplog.text


async def test_yaml_mode_with_resource_configured_is_silent(
    hass: HomeAssistant, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    await _lovelace(
        hass,
        {"mode": "yaml", "resources": [{"url": CURRENT_URL, "type": "module"}]},
    )
    caplog.set_level(logging.WARNING)

    await setup(hass, make_entry(hass, [zone_data()]))

    assert "Add this entry" not in caplog.text


async def test_resource_removed_with_last_entry(
    hass: HomeAssistant, world: World
) -> None:
    resources = await _lovelace(hass)
    other = await resources.async_create_item(
        {"res_type": "module", "url": "/local/other.js"}
    )
    first = make_entry(hass, [zone_data()])
    second = make_entry(hass, [zone_data()], unique_id="second")
    await setup(hass, first)  # sets up both homes
    assert CURRENT_URL in _urls(resources)

    # Removing one of two homes keeps the resource for the other.
    assert await hass.config_entries.async_remove(first.entry_id) == {
        "require_restart": False
    }
    await hass.async_block_till_done()
    assert CURRENT_URL in _urls(resources)

    await hass.config_entries.async_remove(second.entry_id)
    await hass.async_block_till_done()
    assert _urls(resources) == ["/local/other.js"]
    assert [item["id"] for item in resources.async_items()] == [other["id"]]


async def test_resource_not_added_by_us_is_not_removed(
    hass: HomeAssistant, world: World
) -> None:
    resources = await _lovelace(hass)
    await resources.async_create_item({"res_type": "module", "url": CURRENT_URL})
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert _urls(resources) == [CURRENT_URL]


async def test_setup_without_lovelace_still_works(
    hass: HomeAssistant, world: World
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    assert coordinator is not None
    assert DOMAIN in hass.config.components

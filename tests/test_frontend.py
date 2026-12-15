"""Tests for the dashboard bundle's static path and Lovelace resource (frontend.py)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.comfort_optimizer.const import DOMAIN
from custom_components.comfort_optimizer.frontend import JS_PATH, URL_BASE
from custom_components.comfort_optimizer.frontend import _STORE_KEY as STORE_KEY
from tests.test_coordinator import (
    AFTERNOON,
    HANDS_OFF,
    World,
    make_entry,
    setup,
    zone_data,
)

VERSION = json.loads(
    (Path(__file__).parent.parent / "custom_components/comfort_optimizer/manifest.json").read_text(
        encoding="utf-8"
    )
)["version"]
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
    hass: HomeAssistant,
    world: World,
    hass_client,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    assert coordinator is not None
    assert DOMAIN in hass.config.components
    assert "dashboard resource" not in caplog.text
    assert "can't be registered" not in caplog.text

    response = await (await hass_client()).get(f"{URL_BASE}/comfort-optimizer.js")
    assert response.status == 200


def _owned(hass_storage: dict[str, Any], resource_id: str) -> None:
    hass_storage[STORE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": STORE_KEY,
        "data": {"resource_id": resource_id},
    }


async def test_resource_created_before_restart_is_removed(
    hass: HomeAssistant, world: World, hass_storage: dict[str, Any]
) -> None:
    """A fresh start that finds the ownership record still removes the resource."""
    resources = await _lovelace(hass)
    ours = await resources.async_create_item(
        {"res_type": "module", "url": f"{JS_PATH}?v=0.0.1"}
    )
    _owned(hass_storage, ours["id"])
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    assert _urls(resources) == [CURRENT_URL]

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert _urls(resources) == []
    assert STORE_KEY not in hass_storage


async def test_stale_ownership_record_is_harmless(
    hass: HomeAssistant, world: World, hass_storage: dict[str, Any]
) -> None:
    resources = await _lovelace(hass)
    other = await resources.async_create_item(
        {"res_type": "module", "url": "/local/other.js"}
    )
    _owned(hass_storage, "gone")
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    # The stale id matched nothing, so setup created and recorded a new
    # resource; that one is removed, the user's own stays.
    assert _urls(resources) == ["/local/other.js"]
    assert [item["id"] for item in resources.async_items()] == [other["id"]]
    assert STORE_KEY not in hass_storage


async def test_resource_undone_when_record_cannot_be_saved(
    hass: HomeAssistant, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    resources = await _lovelace(hass)
    caplog.set_level(logging.WARNING)

    broken = Mock()
    broken.async_save = AsyncMock(side_effect=OSError("disk full"))
    with patch("custom_components.comfort_optimizer.frontend._store", return_value=broken):
        entry = make_entry(hass, [zone_data()])
        coordinator = await setup(hass, entry)

    assert coordinator is not None  # the home is set up regardless
    assert _urls(resources) == []  # no orphaned resource
    assert "Could not record the dashboard resource" in caplog.text


async def test_a_failing_static_path_does_not_fail_setup(
    hass: HomeAssistant,
    world: World,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING)
    with patch(
        "custom_components.comfort_optimizer.frontend.StaticPathConfig",
        side_effect=RuntimeError("path taken"),
    ):
        entry = make_entry(hass, [zone_data()])
        coordinator = await setup(hass, entry)

    assert coordinator is not None
    assert entry.state is ConfigEntryState.LOADED
    assert "Could not serve the dashboard files" in caplog.text

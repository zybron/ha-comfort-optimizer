"""Tests for the in-place settings write path (live.py)."""

from __future__ import annotations

import asyncio
from datetime import time
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.comfort_optimizer import _async_reload_entry
from custom_components.comfort_optimizer.const import CONF_CLIMATE, CONF_OVERRIDES
from custom_components.comfort_optimizer.live import (
    async_reset_zone,
    async_set_home_values,
    async_set_zone_values,
)
from tests.test_coordinator import (
    AFTERNOON,
    HANDS_OFF,
    CLIMATE_2,
    World,
    make_entry,
    setup,
    zone_data,
    zone_named,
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


@pytest.fixture
def reload_mock(hass: HomeAssistant):
    with patch.object(hass.config_entries, "async_reload", AsyncMock()) as mock:
        yield mock


async def test_home_value_applies_without_reload(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    assert coordinator.settings.max_temp == 78

    await async_set_home_values(
        hass, entry, {"max_temp": 79.5, "quiet_start": time(21, 30)}
    )
    await hass.async_block_till_done()

    reload_mock.assert_not_called()
    assert entry.options["max_temp"] == 79.5
    assert entry.options["quiet_start"] == "21:30:00"
    assert coordinator.settings.max_temp == 79.5
    assert coordinator.settings.quiet_start == time(21, 30)
    # A zone without its own override follows the home value at once.
    assert zone.settings.max_temp == 79.5
    assert coordinator.home_cfg["max_temp"] == 79.5


async def test_zone_override_applies_and_none_clears(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    zone = zone_named(coordinator)
    sub = next(iter(entry.subentries.values()))

    await async_set_zone_values(
        hass, entry, sub.subentry_id, {"max_temp": 80, "sleep_start": time(22, 0)}
    )
    await hass.async_block_till_done()
    assert entry.subentries[sub.subentry_id].data[CONF_OVERRIDES] == {
        "max_temp": 80,
        "sleep_start": "22:00:00",
    }
    assert zone.settings.max_temp == 80
    assert zone.settings.sleep_start == time(22, 0)
    assert coordinator.settings.max_temp == 78

    await async_set_zone_values(hass, entry, sub.subentry_id, {"max_temp": None})
    await hass.async_block_till_done()
    assert entry.subentries[sub.subentry_id].data[CONF_OVERRIDES] == {
        "sleep_start": "22:00:00"
    }
    assert zone.settings.max_temp == 78
    assert zone.settings.sleep_start == time(22, 0)

    await async_reset_zone(hass, entry, sub.subentry_id)
    await hass.async_block_till_done()
    assert entry.subentries[sub.subentry_id].data[CONF_OVERRIDES] == {}
    assert zone.settings.sleep_start == coordinator.settings.sleep_start
    reload_mock.assert_not_called()


async def test_refused_value_changes_nothing(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    sub = next(iter(entry.subentries.values()))
    options = dict(entry.options)
    data = dict(sub.data)

    with pytest.raises(ServiceValidationError) as home_err:
        await async_set_home_values(hass, entry, {"min_temp_awake": 85})
    assert home_err.value.translation_domain == "comfort_optimizer"
    assert home_err.value.translation_key == "comfort_invalid"

    with pytest.raises(ServiceValidationError) as zone_err:
        await async_set_zone_values(hass, entry, sub.subentry_id, {"min_temp_awake": 85})
    assert zone_err.value.translation_key == "comfort_invalid"

    with pytest.raises(ServiceValidationError) as missing:
        await async_set_zone_values(hass, entry, "nope", {"max_temp": 80})
    assert missing.value.translation_key == "zone_not_found"

    # A home value that would break a zone's own override is refused too.
    await async_set_zone_values(hass, entry, sub.subentry_id, {"min_temp_awake": 72})
    with pytest.raises(ServiceValidationError) as breaks_zone:
        await async_set_home_values(hass, entry, {"max_temp": 71})
    assert breaks_zone.value.translation_key == "zone_overrides_invalid"
    assert breaks_zone.value.translation_placeholders == {"zone": sub.title}

    assert dict(entry.options) == options
    assert coordinator.settings.max_temp == 78
    assert dict(entry.subentries[sub.subentry_id].data) == {
        **data,
        CONF_OVERRIDES: {"min_temp_awake": 72},
    }
    # Nothing was written by the refused calls, so nothing is left to skip.
    assert coordinator.skip_reload == 0
    reload_mock.assert_not_called()


async def test_structural_change_still_reloads(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    sub = next(iter(entry.subentries.values()))

    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, CONF_CLIMATE: CLIMATE_2}
    )
    await hass.async_block_till_done()

    reload_mock.assert_awaited_once_with(entry.entry_id)


async def test_two_quick_edits_both_land(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    sub = next(iter(entry.subentries.values()))

    await asyncio.gather(
        async_set_home_values(hass, entry, {"max_temp": 79}),
        async_set_home_values(hass, entry, {"min_temp_awake": 69}),
        async_set_zone_values(hass, entry, sub.subentry_id, {"humidity_goal": 50}),
        async_set_zone_values(hass, entry, sub.subentry_id, {"unocc_max_temp": 83}),
    )
    await hass.async_block_till_done()

    assert coordinator.settings.max_temp == 79
    assert coordinator.settings.min_temp_awake == 69
    zone = zone_named(coordinator)
    assert zone.settings.humidity_goal == 50
    assert zone.settings.unocc_max_temp == 83
    reload_mock.assert_not_called()
    assert coordinator.skip_reload == 0

    # The flag is not stuck: a genuine change afterwards reloads.
    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, CONF_CLIMATE: CLIMATE_2}
    )
    await hass.async_block_till_done()
    reload_mock.assert_awaited_once_with(entry.entry_id)


async def test_write_without_change_does_not_swallow_a_later_reload(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    sub = next(iter(entry.subentries.values()))

    # The same value again: HA fires no update event for an identical write.
    await async_set_home_values(hass, entry, {"max_temp": 79})
    await async_set_home_values(hass, entry, {"max_temp": 79})
    await async_set_zone_values(hass, entry, sub.subentry_id, {"max_temp": None})
    await hass.async_block_till_done()
    assert coordinator.skip_reload == 0
    reload_mock.assert_not_called()

    hass.config_entries.async_update_subentry(
        entry, sub, data={**sub.data, CONF_CLIMATE: CLIMATE_2}
    )
    await hass.async_block_till_done()
    reload_mock.assert_awaited_once_with(entry.entry_id)


async def test_unloaded_entry_is_refused(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    sub = next(iter(entry.subentries.values()))
    assert await hass.config_entries.async_unload(entry.entry_id)

    for call in (
        async_set_home_values(hass, entry, {"max_temp": 79}),
        async_set_zone_values(hass, entry, sub.subentry_id, {"max_temp": 79}),
        async_reset_zone(hass, entry, sub.subentry_id),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await call
        assert err.value.translation_key == "not_loaded"
    assert entry.options["max_temp"] is None


async def test_listener_without_coordinator_reloads(
    hass: HomeAssistant, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])  # never set up: no runtime_data
    await _async_reload_entry(hass, entry)
    reload_mock.assert_awaited_once_with(entry.entry_id)


async def test_failed_write_takes_the_mark_back(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    with patch.object(
        hass.config_entries, "async_update_entry", side_effect=RuntimeError("boom")
    ):
        with pytest.raises(RuntimeError, match="boom"):
            await async_set_home_values(hass, entry, {"max_temp": 79})
    assert coordinator.skip_reload == 0
    assert coordinator.settings.max_temp == 78

"""Tests for the live number and time entities and Reset to home values."""

from __future__ import annotations

from datetime import time
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.comfort_optimizer.const import CONF_OVERRIDES, CONF_UNIT
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from tests.test_coordinator import (
    AFTERNOON,
    HANDS_OFF,
    World,
    make_entry,
    setup,
    zone_data,
)

NUMBER_KEYS = (
    "max_temp",
    "min_temp_awake",
    "min_temp_asleep",
    "humidity_goal",
    "unocc_max_temp",
    "unocc_min_temp",
)
TIME_KEYS = ("sleep_start", "sleep_end", "quiet_start", "quiet_end")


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


def lookup(hass: HomeAssistant, entry, platform: str, key: str, zone_id=None) -> str | None:
    scope = "home" if zone_id is None else zone_id
    return er.async_get(hass).async_get_entity_id(
        platform, "comfort_optimizer", f"{entry.entry_id}_{scope}_{key}"
    )


def entity_id(hass: HomeAssistant, entry, platform: str, key: str, zone_id=None) -> str:
    found = lookup(hass, entry, platform, key, zone_id)
    assert found is not None, (platform, key, zone_id)
    return found


async def test_home_number_sets_value(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data()])
    coordinator = await setup(hass, entry)
    eid = entity_id(hass, entry, "number", "max_temp")
    assert float(hass.states.get(eid).state) == 78
    assert "overridden" not in hass.states.get(eid).attributes

    await hass.services.async_call(
        "number", "set_value", {"entity_id": eid, "value": 79.5}, blocking=True
    )
    await hass.async_block_till_done()

    assert entry.options["max_temp"] == 79.5
    assert coordinator.settings.max_temp == 79.5
    assert float(hass.states.get(eid).state) == 79.5
    reload_mock.assert_not_called()

    time_eid = entity_id(hass, entry, "time", "quiet_start")
    await hass.services.async_call(
        "time", "set_value", {"entity_id": time_eid, "time": "21:30:00"}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options["quiet_start"] == "21:30:00"
    assert hass.states.get(time_eid).state == "21:30:00"
    reload_mock.assert_not_called()

    # A refused value raises and changes nothing.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, entry, "number", "min_temp_awake"), "value": 90},
            blocking=True,
        )
    assert entry.options["max_temp"] == 79.5
    assert float(hass.states.get(eid).state) == 79.5


async def test_zone_number_shows_effective_and_overridden(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(hass, [zone_data(**{CONF_OVERRIDES: {"max_temp": 80}})])
    coordinator = await setup(hass, entry)
    zone_id = next(iter(entry.subentries))
    max_eid = entity_id(hass, entry, "number", "max_temp", zone_id)
    humid_eid = entity_id(hass, entry, "number", "humidity_goal", zone_id)

    state = hass.states.get(max_eid)
    assert float(state.state) == 80
    assert state.attributes["overridden"] is True
    state = hass.states.get(humid_eid)
    assert float(state.state) == coordinator.settings.humidity_goal
    assert state.attributes["overridden"] is False

    # Setting a zone value overrides it; the home value stays.
    await hass.services.async_call(
        "number", "set_value", {"entity_id": humid_eid, "value": 50}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(humid_eid)
    assert float(state.state) == 50
    assert state.attributes["overridden"] is True
    assert entry.subentries[zone_id].data[CONF_OVERRIDES]["humidity_goal"] == 50
    assert coordinator.settings.humidity_goal != 50

    sleep_eid = entity_id(hass, entry, "time", "sleep_start", zone_id)
    assert hass.states.get(sleep_eid).attributes["overridden"] is False
    await hass.services.async_call(
        "time", "set_value", {"entity_id": sleep_eid, "time": "22:15:00"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(sleep_eid).state == "22:15:00"
    assert hass.states.get(sleep_eid).attributes["overridden"] is True
    reload_mock.assert_not_called()


async def test_override_kept_when_home_changes(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    """Review Focus 2: an override stays, even when it equals the home value."""
    entry = make_entry(hass, [zone_data(**{CONF_OVERRIDES: {"max_temp": 78}})])
    await setup(hass, entry)
    zone_id = next(iter(entry.subentries))
    zone_eid = entity_id(hass, entry, "number", "max_temp", zone_id)
    home_eid = entity_id(hass, entry, "number", "max_temp")
    # Equal to the home value, yet overridden.
    assert float(hass.states.get(zone_eid).state) == 78
    assert hass.states.get(zone_eid).attributes["overridden"] is True

    await hass.services.async_call(
        "number", "set_value", {"entity_id": home_eid, "value": 82}, blocking=True
    )
    await hass.async_block_till_done()

    assert float(hass.states.get(home_eid).state) == 82
    assert float(hass.states.get(zone_eid).state) == 78
    assert hass.states.get(zone_eid).attributes["overridden"] is True
    assert entry.subentries[zone_id].data[CONF_OVERRIDES] == {"max_temp": 78}
    reload_mock.assert_not_called()


async def test_reset_button_clears_overrides(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    entry = make_entry(
        hass,
        [zone_data(**{CONF_OVERRIDES: {"max_temp": 80, "sleep_start": "22:00:00"}})],
    )
    coordinator = await setup(hass, entry)
    zone_id = next(iter(entry.subentries))
    button = entity_id(hass, entry, "button", "reset_overrides", zone_id)
    max_eid = entity_id(hass, entry, "number", "max_temp", zone_id)
    assert float(hass.states.get(max_eid).state) == 80

    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    await hass.async_block_till_done()

    assert entry.subentries[zone_id].data[CONF_OVERRIDES] == {}
    assert float(hass.states.get(max_eid).state) == coordinator.settings.max_temp
    assert hass.states.get(max_eid).attributes["overridden"] is False
    sleep_eid = entity_id(hass, entry, "time", "sleep_start", zone_id)
    assert hass.states.get(sleep_eid).attributes["overridden"] is False
    reload_mock.assert_not_called()


async def test_zone_has_no_quiet_time_entities(
    hass: HomeAssistant, world: World
) -> None:
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    zone_id = next(iter(entry.subentries))

    for key in TIME_KEYS:
        assert lookup(hass, entry, "time", key) is not None
    for key in NUMBER_KEYS:
        assert lookup(hass, entry, "number", key) is not None
        assert lookup(hass, entry, "number", key, zone_id) is not None
    assert lookup(hass, entry, "time", "sleep_start", zone_id) is not None
    assert lookup(hass, entry, "time", "sleep_end", zone_id) is not None
    assert lookup(hass, entry, "time", "quiet_start", zone_id) is None
    assert lookup(hass, entry, "time", "quiet_end", zone_id) is None
    assert lookup(hass, entry, "button", "reset_overrides") is None


@pytest.mark.parametrize(
    ("unit", "units", "temp_limits"),
    [
        (UNIT_F, US_CUSTOMARY_SYSTEM, (40.0, 95.0, 0.5)),
        (UNIT_C, METRIC_SYSTEM, (4.5, 35.0, 0.25)),
    ],
    ids=["fahrenheit", "celsius"],
)
async def test_number_limits_follow_unit(
    hass: HomeAssistant, world: World, unit, units, temp_limits
) -> None:
    hass.config.units = units
    entry = make_entry(hass, [zone_data()])
    hass.config_entries.async_update_entry(entry, data={CONF_UNIT: unit})
    await setup(hass, entry)
    zone_id = next(iter(entry.subentries))

    for scope in (None, zone_id):
        for key in NUMBER_KEYS:
            attrs = hass.states.get(entity_id(hass, entry, "number", key, scope)).attributes
            if key == "humidity_goal":
                expected = (20.0, 80.0, 1.0)
                assert attrs["unit_of_measurement"] == "%"
            else:
                expected = temp_limits
                assert attrs["unit_of_measurement"] == unit
            assert (attrs["min"], attrs["max"], attrs["step"]) == expected, key


async def test_home_change_reaches_a_following_zone_at_once(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    """No refresh wait: a non-overridden zone entity follows in the same call."""
    entry = make_entry(hass, [zone_data()])
    await setup(hass, entry)
    zone_id = next(iter(entry.subentries))
    zone_eid = entity_id(hass, entry, "number", "max_temp", zone_id)
    zone_sleep = entity_id(hass, entry, "time", "sleep_start", zone_id)
    assert float(hass.states.get(zone_eid).state) == 78

    # No block_till_done and no clock advance between the write and the reads.
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": entity_id(hass, entry, "number", "max_temp"), "value": 81},
        blocking=True,
    )
    assert float(hass.states.get(zone_eid).state) == 81
    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": entity_id(hass, entry, "time", "sleep_start"), "time": "23:00:00"},
        blocking=True,
    )
    assert hass.states.get(zone_sleep).state == "23:00:00"


async def test_home_unit_differs_from_system_unit(
    hass: HomeAssistant, world: World, reload_mock: AsyncMock
) -> None:
    """HA must not convert: shown unit and limits stay the home's, no float noise."""
    hass.config.units = METRIC_SYSTEM
    entry = make_entry(hass, [zone_data()])
    assert entry.data[CONF_UNIT] == UNIT_F
    await setup(hass, entry)
    eid = entity_id(hass, entry, "number", "max_temp")

    state = hass.states.get(eid)
    assert state.attributes["unit_of_measurement"] == UNIT_F
    assert (state.attributes["min"], state.attributes["max"]) == (40.0, 95.0)
    assert state.attributes["step"] == 0.5
    assert float(state.state) == 78

    await hass.services.async_call(
        "number", "set_value", {"entity_id": eid, "value": 79.3}, blocking=True
    )
    await hass.async_block_till_done()
    assert entry.options["max_temp"] == 79.3
    assert float(hass.states.get(eid).state) == 79.3

"""Tests for the config validation shared by the flows and live controls."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry

from custom_components.comfort_optimizer.const import (
    CONF_BEDROOM,
    CONF_CLIMATE,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_MIN_GAP,
    CONF_NAME,
    CONF_OVERRIDES,
    CONF_POWER_SENSOR,
    CONF_RATED_KW,
    CONF_UNIT,
    DOMAIN,
    SUBENTRY_ZONE,
)
from custom_components.comfort_optimizer.core.validation import UNIT_F
from custom_components.comfort_optimizer.validation import (
    comfort_from_input,
    validate_zone,
    zone_with_invalid_overrides,
)

CLIMATE = "climate.test_hvac"


def zone_subentry(
    title: str, overrides: dict[str, Any] | None = None
) -> ConfigSubentryData:
    return ConfigSubentryData(
        data={
            CONF_NAME: title,
            CONF_CLIMATE: CLIMATE,
            CONF_OVERRIDES: overrides or {},
        },
        subentry_type=SUBENTRY_ZONE,
        title=title,
        unique_id=None,
    )


def home_entry(*zones: ConfigSubentryData) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_UNIT: UNIT_F},
        subentries_data=list(zones),
    )


def zone(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        CONF_NAME: "Main",
        CONF_CLIMATE: CLIMATE,
        CONF_POWER_SENSOR: None,
        CONF_RATED_KW: 3.5,
        CONF_DEHUMIDIFIER: None,
        CONF_DEHUM_POWER_SENSOR: None,
        CONF_DEHUM_RATED_W: None,
        CONF_BEDROOM: False,
        CONF_MIN_GAP: 2.0,
    }
    data.update(changes)
    return data


async def test_validate_zone_rejects_duplicate_name(hass: HomeAssistant) -> None:
    # The only duplicate check the zone dialog makes today is on the name
    # (test_config_flow.test_zone_name_taken); a second zone on the same
    # climate entity is accepted.
    hass.states.async_set(
        CLIMATE, "heat_cool", {"hvac_modes": ["off", "heat", "cool", "heat_cool"]}
    )
    entry = home_entry(zone_subentry("Main"))

    errors = validate_zone(hass, UNIT_F, zone(name="mAIN"), entry, None)

    assert errors == {CONF_NAME: "name_taken"}


async def test_validate_zone_accepts_own_name_when_reconfiguring(
    hass: HomeAssistant,
) -> None:
    hass.states.async_set(
        CLIMATE, "heat_cool", {"hvac_modes": ["off", "heat", "cool", "heat_cool"]}
    )
    entry = home_entry(zone_subentry("Main"))
    (own_id,) = entry.subentries

    assert validate_zone(hass, UNIT_F, zone(), entry, own_id) == {}


def test_zone_with_invalid_overrides_names_zone() -> None:
    entry = home_entry(
        zone_subentry("Downstairs", {"max_temp": 76}),
        zone_subentry("Upstairs", {"min_temp_awake": 79}),  # above max 78
    )

    assert zone_with_invalid_overrides(entry, {}, UNIT_F) == "Upstairs"
    assert zone_with_invalid_overrides(entry, {"max_temp": 80}, UNIT_F) is None


def test_comfort_from_input_formats_times() -> None:
    result = comfort_from_input(
        {"sleep_start": time(23, 0), "max_temp": 78, "min_temp_awake": None}
    )

    assert result == {"sleep_start": "23:00:00", "max_temp": 78}

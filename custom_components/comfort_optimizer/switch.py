"""Switches: enabled, windows open and Window suggestions; each zone's shadow mode and alerts."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ComfortConfigEntry
from .const import CONF_COMFORT_ALERTS, CONF_WINDOW_SUGGESTIONS, DOMAIN
from .coordinator import HomeCoordinator
from .core.windows import STATE_OPEN
from .entity import ComfortControl
from .live import async_set_home_flags, async_set_zone_flags

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the home switches, then each zone's switch to its subentry."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            EnabledSwitch(coordinator),
            WindowsOpenSwitch(coordinator),
            WindowSuggestionsSwitch(coordinator),
        ]
    )
    for zone_id in coordinator.zones:
        async_add_entities(
            [ShadowSwitch(coordinator, zone_id), ComfortAlertsSwitch(coordinator, zone_id)],
            config_subentry_id=zone_id,
        )


class EnabledSwitch(ComfortControl, SwitchEntity):
    """Master on/off. The home store holds the flag (no RestoreEntity)."""

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "enabled")

    @property
    def is_on(self) -> bool:
        return self.coordinator.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_enabled(False)
        self.async_write_ha_state()


class WindowsOpenSwitch(ComfortControl, SwitchEntity):
    """The window state in button mode; in sensors mode the sensors decide it."""

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "windows_open")

    @property
    def is_on(self) -> bool:
        return self.coordinator.windows.state == STATE_OPEN

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        if self.coordinator.sensors_mode:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="windows_from_sensors"
            )
        await self.coordinator.async_set_windows_open(on)
        self.async_write_ha_state()


class ShadowSwitch(ComfortControl, SwitchEntity):
    """Plan and log without writing. The zone store holds the flag (no RestoreEntity)."""

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "shadow_mode", zone_id)

    @property
    def is_on(self) -> bool | None:
        zone = self.zone
        return None if zone is None else zone.shadow

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, shadow: bool) -> None:
        if (zone := self.zone) is not None:
            await zone.async_set_shadow(shadow)
            self.async_write_ha_state()


class WindowSuggestionsSwitch(ComfortControl, SwitchEntity):
    """Whether the window notices are sent. Stored in the entry options (missing: on)."""

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "window_suggestions")

    @property
    def is_on(self) -> bool:
        return bool(self.coordinator.home_cfg.get(CONF_WINDOW_SUGGESTIONS, True))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        coordinator = self.coordinator
        await async_set_home_flags(
            self.hass, coordinator.config_entry, {CONF_WINDOW_SUGGESTIONS: on}
        )


class ComfortAlertsSwitch(ComfortControl, SwitchEntity):
    """Whether this zone's comfort alert is sent. Stored in the zone subentry (missing: on)."""

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "comfort_alerts", zone_id)

    @property
    def is_on(self) -> bool | None:
        zone = self.zone
        return None if zone is None else bool(zone.cfg.get(CONF_COMFORT_ALERTS, True))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        if self._zone_id is not None:
            await async_set_zone_flags(
                self.hass,
                self.coordinator.config_entry,
                self._zone_id,
                {CONF_COMFORT_ALERTS: on},
            )

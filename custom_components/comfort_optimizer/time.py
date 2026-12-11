"""Live comfort time entities: sleep hours (home and zones) and quiet hours (home only)."""

from __future__ import annotations

from datetime import time
from typing import Any

from homeassistant.components.time import TimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ComfortConfigEntry
from .const import CONF_OVERRIDES
from .coordinator import HomeCoordinator
from .entity import ComfortControl
from .live import async_set_home_values, async_set_zone_values

PARALLEL_UPDATES = 1

SLEEP_KEYS = ("sleep_start", "sleep_end")
# Quiet hours are the home's only: window notices are a home matter.
QUIET_KEYS = ("quiet_start", "quiet_end")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the home's times, then each zone's sleep times to its subentry."""
    coordinator = entry.runtime_data
    async_add_entities([ComfortTime(coordinator, key) for key in (*SLEEP_KEYS, *QUIET_KEYS)])
    for zone_id in coordinator.zones:
        async_add_entities(
            [ComfortTime(coordinator, key, zone_id) for key in SLEEP_KEYS],
            config_subentry_id=zone_id,
        )


class ComfortTime(ComfortControl, TimeEntity):
    """One comfort time, of the home (`zone_id` None) or of a zone."""

    def __init__(
        self, coordinator: HomeCoordinator, key: str, zone_id: str | None = None
    ) -> None:
        super().__init__(coordinator, key, zone_id)
        self._key = key

    @property
    def native_value(self) -> time | None:
        if self._zone_id is None:
            return getattr(self.coordinator.settings, self._key)
        zone = self.zone
        return None if zone is None else getattr(zone.settings, self._key)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._zone_id is None:
            return None
        zone = self.zone
        if zone is None:
            return None
        return {"overridden": self._key in (zone.cfg.get(CONF_OVERRIDES) or {})}

    async def async_set_value(self, value: time) -> None:
        entry = self.coordinator.config_entry
        if self._zone_id is None:
            await async_set_home_values(self.hass, entry, {self._key: value})
        else:
            await async_set_zone_values(self.hass, entry, self._zone_id, {self._key: value})
        self.async_write_ha_state()

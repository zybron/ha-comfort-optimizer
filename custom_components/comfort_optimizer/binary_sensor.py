"""The home's windows-favorable binary sensor: outdoor air would help now."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ComfortConfigEntry
from .coordinator import HomeCoordinator
from .entity import ComfortEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the home's binary sensor."""
    async_add_entities([WindowsFavorableSensor(entry.runtime_data)])


class WindowsFavorableSensor(ComfortEntity, BinarySensorEntity):
    """On while opening the windows would help; attribute `reason`."""

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "windows_favorable")

    @property
    def is_on(self) -> bool:
        return self.coordinator.favorable

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"reason": self.coordinator.favorable_reason}

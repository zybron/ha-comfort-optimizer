"""Buttons of each zone: resume (end a manual-change pause or a hand-set off) and reset learning."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ComfortConfigEntry
from .coordinator import HomeCoordinator
from .entity import ComfortControl

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add each zone's buttons to its subentry."""
    coordinator = entry.runtime_data
    for zone_id in coordinator.zones:
        async_add_entities(
            [ResumeButton(coordinator, zone_id), ResetLearningButton(coordinator, zone_id)],
            config_subentry_id=zone_id,
        )


class ResumeButton(ComfortControl, ButtonEntity):
    """Ends a manual-change pause, or a hand-set off, now."""

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "resume", zone_id)

    async def async_press(self) -> None:
        if (zone := self.zone) is not None:
            await zone.async_resume()


class ResetLearningButton(ComfortControl, ButtonEntity):
    """Forgets the zone's samples and learned models."""

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "reset_learning", zone_id)

    async def async_press(self) -> None:
        if (zone := self.zone) is not None:
            await zone.async_reset_learning()

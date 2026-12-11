"""Live comfort number entities: the home's values and each zone's effective values.

A change goes through live.py, so it is validated like the dialogs, stored and
applied in place with no reload. A zone entity shows the effective value (the
home's unless the zone overrides it); its `overridden` attribute says which.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ComfortConfigEntry
from .const import CONF_OVERRIDES
from .core.types import ComfortSettings
from .coordinator import HomeCoordinator
from .entity import ComfortControl
from .live import async_set_home_values, async_set_zone_values

PARALLEL_UPDATES = 1

# The comfort values with a number entity (the key is also the setting's name).
TEMPERATURE_KEYS = (
    "max_temp",
    "min_temp_awake",
    "min_temp_asleep",
    "unocc_max_temp",
    "unocc_min_temp",
)
HUMIDITY_KEYS = ("humidity_goal",)
KEYS = (
    "max_temp",
    "min_temp_awake",
    "min_temp_asleep",
    "humidity_goal",
    "unocc_max_temp",
    "unocc_min_temp",
)

# Entity limits only; validity is decided by the live functions.
TEMP_LIMITS = {
    UnitOfTemperature.FAHRENHEIT: (40.0, 95.0, 0.5),
    UnitOfTemperature.CELSIUS: (4.5, 35.0, 0.25),
}
HUMIDITY_LIMITS = (20.0, 80.0, 1.0)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the home's numbers, then each zone's to its subentry."""
    coordinator = entry.runtime_data
    async_add_entities([ComfortNumber(coordinator, key) for key in KEYS])
    for zone_id in coordinator.zones:
        async_add_entities(
            [ComfortNumber(coordinator, key, zone_id) for key in KEYS],
            config_subentry_id=zone_id,
        )


class ComfortNumber(ComfortControl, NumberEntity):
    """One comfort value, of the home (`zone_id` None) or of a zone."""

    _attr_mode = NumberMode.BOX

    def __init__(
        self, coordinator: HomeCoordinator, key: str, zone_id: str | None = None
    ) -> None:
        super().__init__(coordinator, key, zone_id)
        self._key = key
        if key in HUMIDITY_KEYS:
            low, high, step = HUMIDITY_LIMITS
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_device_class = NumberDeviceClass.HUMIDITY
        else:
            low, high, step = TEMP_LIMITS[coordinator.ha_unit]
            self._attr_native_unit_of_measurement = coordinator.ha_unit
            # No temperature device class: HA would convert to the system unit,
            # changing the limits and adding float noise to written values.
        self._attr_native_min_value = low
        self._attr_native_max_value = high
        self._attr_native_step = step

    @property
    def native_value(self) -> float | None:
        settings = self._settings
        return None if settings is None else getattr(settings, self._key)

    @property
    def _settings(self) -> ComfortSettings | None:
        """The settings this entity shows: the home's, or the zone's effective ones."""
        if self._zone_id is None:
            return self.coordinator.settings
        zone = self.zone
        return None if zone is None else zone.settings

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self._zone_id is None:
            return None
        zone = self.zone
        if zone is None:
            return None
        return {"overridden": self._key in (zone.cfg.get(CONF_OVERRIDES) or {})}

    async def async_set_native_value(self, value: float) -> None:
        # Two decimals: no float noise from the entity's number handling.
        value = round(float(value), 2)
        entry = self.coordinator.config_entry
        if self._zone_id is None:
            await async_set_home_values(self.hass, entry, {self._key: value})
        else:
            await async_set_zone_values(self.hass, entry, self._zone_id, {self._key: value})
        self.async_write_ha_state()

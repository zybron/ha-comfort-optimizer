"""The base entity, the devices and the plan rows shared by the platforms.

There is one home device (identifier `(DOMAIN, entry_id)`, named after the
integration) and one device per zone (identifier
`(DOMAIN, f"{entry_id}_{zone_id}")`, named after the zone, linked to the home
device). The zone id is the zone's subentry id, so unique ids
(`f"{entry_id}_{zone_id}_{key}"`, `f"{entry_id}_home_{key}"`) never depend on
the climate entity and survive a device swap.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN, TITLE
from .coordinator import HomeCoordinator
from .core.types import Plan
from .zone import ZoneRuntime

# The most plan steps shown (36 h of 15-minute steps).
MAX_PLAN_ROWS = 144
# Temperatures in the plan rows are rounded to 1 decimal. Prices keep 3: at 1
# decimal, typical prices per kWh (0.15, 0.40) would lose their differences.
# Predicted RH (%) is rounded like the temperatures.
TEMP_DECIMALS = 1
PRICE_DECIMALS = 3


def home_device_info(entry_id: str) -> DeviceInfo:
    """The home device."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry_id)},
        name=TITLE,
        entry_type=DeviceEntryType.SERVICE,
    )


def async_register_home_device(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Create (or update) the home device; return its device id.

    Done before the platforms are set up, so the zone devices can link to it.
    """
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=TITLE,
        entry_type=DeviceEntryType.SERVICE,
    )
    return device.id


def _number(value: float | None, decimals: int) -> float | None:
    """`value` rounded, or None when missing or not finite."""
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), decimals)


def plan_rows(
    plan: Plan | None, rh_pred: Sequence[float | None] = ()
) -> list[dict[str, Any]]:
    """The plan's steps for the status sensor and the diagnostics (at most 144).

    Each row is `{t, low, high, t_pred, rh_pred, price}`: `t` is the step start
    as local ISO time, `low` / `high` the step's comfort limits, `t_pred` the
    predicted indoor temperature and `rh_pred` the predicted indoor RH (%)
    (1 decimal; `rh_pred` per step from the zone, None where there is none),
    `price` the step's price. A missing or non-finite number is None.
    """
    if plan is None:
        return []
    return [
        {
            "t": dt_util.as_local(step.t).isoformat(),
            "low": _number(step.low, TEMP_DECIMALS),
            "high": _number(step.high, TEMP_DECIMALS),
            "t_pred": _number(step.t_pred, TEMP_DECIMALS),
            "rh_pred": _number(rh_pred[k], TEMP_DECIMALS) if k < len(rh_pred) else None,
            "price": _number(step.price, PRICE_DECIMALS),
        }
        for k, step in enumerate(plan.steps[:MAX_PLAN_ROWS])
    ]


class ComfortEntity(CoordinatorEntity[HomeCoordinator]):
    """An entity of the home (`zone_id` None) or of one zone.

    The name comes from the translations (`translation_key` = `key`). A zone
    entity reads its ZoneRuntime by zone id; while the zone is missing from
    the coordinator (mid-reload) the entity is unavailable.
    """

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: HomeCoordinator, key: str, zone_id: str | None = None
    ) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._zone_id = zone_id
        self._attr_translation_key = key
        if zone_id is None:
            self._attr_unique_id = f"{entry.entry_id}_home_{key}"
            self._attr_device_info = home_device_info(entry.entry_id)
        else:
            self._attr_unique_id = f"{entry.entry_id}_{zone_id}_{key}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, f"{entry.entry_id}_{zone_id}")},
                name=entry.subentries[zone_id].title,
                entry_type=DeviceEntryType.SERVICE,
                via_device_id=coordinator.home_device_id,
            )

    @property
    def zone(self) -> ZoneRuntime | None:
        """The zone's runtime, or None (a home entity, or the zone is missing)."""
        if self._zone_id is None:
            return None
        return self.coordinator.zones.get(self._zone_id)

    @property
    def available(self) -> bool:
        """Unavailable while the last refresh failed, or the zone is missing."""
        return super().available and (self._zone_id is None or self.zone is not None)


class ComfortControl(ComfortEntity):
    """A switch or button: usable even while the last refresh failed.

    Its state is held by the coordinator or the zone (always valid), and
    turning control off must stay possible when a cycle has failed.
    """

    @property
    def available(self) -> bool:
        """Unavailable only while the zone is missing."""
        return self._zone_id is None or self.zone is not None

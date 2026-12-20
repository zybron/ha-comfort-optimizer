"""Sensors of the home (cost and minutes outside) and of each zone.

Zone sensors: the status (with the plan as an attribute, not recorded), the
target band, the plan's reason, the model error, the cost today, the Est. saved
today and the minutes outside.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import ComfortConfigEntry
from .coordinator import HomeCoordinator
from .core.validation import UNIT_C
from .entity import ComfortEntity, plan_rows
from .monitor import Period
from .zone import ZoneStatus

PARALLEL_UPDATES = 0
# The longest state Home Assistant accepts.
MAX_STATE_LEN = 255
# Appended to the reason while the plan borrows prices (spec: tomorrow's
# prices missing, the last known day's pattern is used).
PRICES_ESTIMATED = " (prices estimated)"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ComfortConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the home sensors, then each zone's sensors to its subentry."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            CostTodaySensor(coordinator),
            HomeSavedTodaySensor(coordinator),
            MinutesOutsideSensor(coordinator, "today"),
            MinutesOutsideSensor(coordinator, "month"),
        ]
    )
    for zone_id in coordinator.zones:
        async_add_entities(
            [
                StatusSensor(coordinator, zone_id),
                TargetSensor(coordinator, zone_id, "low"),
                TargetSensor(coordinator, zone_id, "high"),
                ReasonSensor(coordinator, zone_id),
                ModelErrorSensor(coordinator, zone_id),
                ZoneCostTodaySensor(coordinator, zone_id),
                ZoneSavedTodaySensor(coordinator, zone_id),
                MinutesOutsideSensor(coordinator, "today", zone_id),
                MinutesOutsideSensor(coordinator, "month", zone_id),
            ],
            config_subentry_id=zone_id,
        )


def _home_unit(coordinator: HomeCoordinator) -> UnitOfTemperature:
    return UnitOfTemperature(coordinator.ha_unit)


class CostTodaySensor(ComfortEntity, SensorEntity):
    """The estimated HVAC and dehumidifier cost today (resets at local midnight)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "cost_today")

    @property
    def native_unit_of_measurement(self) -> str:
        return self.hass.config.currency

    @property
    def native_value(self) -> float:
        return self.coordinator.cost_today

    @property
    def last_reset(self) -> datetime:
        return dt_util.start_of_local_day()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"price_fallback": self.coordinator.price_fallback}


class ZoneCostTodaySensor(ComfortEntity, SensorEntity):
    """One zone's estimated HVAC and dehumidifier cost today (resets at local midnight)."""

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "cost_today", zone_id)
        self._cost_zone_id = zone_id

    @property
    def native_unit_of_measurement(self) -> str:
        return self.hass.config.currency

    @property
    def native_value(self) -> float:
        return self.coordinator.monitor.zone_cost_today(self._cost_zone_id)

    @property
    def last_reset(self) -> datetime:
        return dt_util.start_of_local_day()


class HomeSavedTodaySensor(ComfortEntity, SensorEntity):
    """Est. saved today, summed over the zones that have a baseline.

    Unavailable while no zone has one.
    """

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: HomeCoordinator) -> None:
        super().__init__(coordinator, "saved_today")

    @property
    def native_unit_of_measurement(self) -> str:
        return self.hass.config.currency

    @property
    def native_value(self) -> float | None:
        return self.coordinator.saved_today

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.saved_today is not None

    @property
    def last_reset(self) -> datetime:
        return dt_util.start_of_local_day()


class ZoneSavedTodaySensor(ComfortEntity, SensorEntity):
    """One zone's Est. saved today: its baseline's cost minus its actual cost.

    The baseline is what the zone's own thermostat (and dehumidifier) would
    have cost, simulated with the learned models. Unavailable without a
    baseline. Attributes: the learned schedule, whether each mode fell back
    to the comfort limit, the history window it came from, when shadow mode
    was left, and whether the dehumidifier is counted.
    """

    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset(
        {"schedule", "cool_fallback", "heat_fallback", "source_start", "source_end"}
    )

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "saved_today", zone_id)

    @property
    def native_unit_of_measurement(self) -> str:
        return self.hass.config.currency

    @property
    def native_value(self) -> float | None:
        zone = self.zone
        return None if zone is None else zone.saved_today()

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def last_reset(self) -> datetime:
        return dt_util.start_of_local_day()

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        zone = self.zone
        baseline = None if zone is None else zone.baseline
        if zone is None or baseline is None:
            return None
        left = zone.left_shadow_at
        return {
            "schedule": baseline.to_dict(),
            "cool_fallback": baseline.cool_fallback,
            "heat_fallback": baseline.heat_fallback,
            "source_start": baseline.source_start.isoformat(),
            "source_end": baseline.source_end.isoformat(),
            "left_shadow_at": None if left is None else left.isoformat(),
            "dehumidifier_included": zone.baseline_includes_dehum,
        }


class MinutesOutsideSensor(ComfortEntity, SensorEntity):
    """Minutes outside the comfort limits, today or this month (home total or one zone)."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self, coordinator: HomeCoordinator, period: Period, zone_id: str | None = None
    ) -> None:
        super().__init__(coordinator, f"minutes_outside_{period}", zone_id)
        self._period: Period = period

    @property
    def native_value(self) -> int:
        return self.coordinator.monitor.minutes(self._zone_id, self._period)

    @property
    def last_reset(self) -> datetime:
        today = dt_util.now().date()
        if self._period == "month":
            today = today.replace(day=1)
        return dt_util.start_of_local_day(today)


class StatusSensor(ComfortEntity, SensorEntity):
    """The zone status; attributes: the plan, pause_until, occupied and more."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [status.value for status in ZoneStatus]
    _unrecorded_attributes = frozenset({"plan"})

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "status", zone_id)

    @property
    def native_value(self) -> str | None:
        zone = self.zone
        return None if zone is None else zone.status.value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        zone = self.zone
        if zone is None:
            return None
        pause = zone.pause_until
        return {
            "plan": plan_rows(zone.plan, zone.rh_pred),
            # The unit of the plan's temperatures (plain ASCII).
            "unit": "C" if zone.unit == UNIT_C else "F",
            "pause_until": None if pause is None else dt_util.as_local(pause).isoformat(),
            # True while the thermostat is held off by hand (no end time).
            "held_off": zone.held_off,
            "occupied": zone.occupied,
            "comfort_at_risk": zone.comfort_at_risk,
            "last_error": zone.last_error,
            "price_fallback": self.coordinator.price_fallback,
        }


class TargetSensor(ComfortEntity, SensorEntity):
    """The low or high of the band the plan applies now (humidity-adjusted high)."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: HomeCoordinator, zone_id: str, end: str) -> None:
        super().__init__(coordinator, f"target_{end}", zone_id)
        self._index = 0 if end == "low" else 1
        self._attr_native_unit_of_measurement = _home_unit(coordinator)

    @property
    def native_value(self) -> float | None:
        zone = self.zone
        band = None if zone is None else zone.band
        return None if band is None else band[self._index]


class ReasonSensor(ComfortEntity, SensorEntity):
    """The plan's plain-text reason; " (prices estimated)" while prices fall back."""

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "reason", zone_id)

    @property
    def native_value(self) -> str | None:
        zone = self.zone
        if zone is None or zone.plan is None:
            return None
        if not self.coordinator.price_fallback:
            return zone.plan.reason[:MAX_STATE_LEN]
        return zone.plan.reason[: MAX_STATE_LEN - len(PRICES_ESTIMATED)] + PRICES_ESTIMATED


class ModelErrorSensor(ComfortEntity, SensorEntity):
    """The thermal model's recent prediction error (RMSE), a temperature difference.

    TEMPERATURE_DELTA converts it as a difference (no offset).
    """

    _attr_device_class = SensorDeviceClass.TEMPERATURE_DELTA
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: HomeCoordinator, zone_id: str) -> None:
        super().__init__(coordinator, "model_error", zone_id)
        self._attr_native_unit_of_measurement = _home_unit(coordinator)

    @property
    def native_value(self) -> float | None:
        zone = self.zone
        if zone is None or zone.params is None:
            return None
        return zone.params.rmse

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        zone = self.zone
        if zone is None or zone.params is None:
            return None
        return {
            "stored_heat_used": zone.params.b > 0,
            "simple_model_error": zone.params.rmse_simple,
        }

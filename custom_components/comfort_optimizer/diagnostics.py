"""Diagnostics: the config (people and notify targets redacted) and the runtime state."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import ComfortConfigEntry
from .const import CONF_NOTIFY_SCRIPT, CONF_NOTIFY_SERVICES, CONF_PEOPLE
from .core.types import HumidityParams, Plan, ThermalParams
from .entity import plan_rows
from .zone import ZoneRuntime

TO_REDACT = {CONF_PEOPLE, CONF_NOTIFY_SERVICES, CONF_NOTIFY_SCRIPT}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ComfortConfigEntry
) -> dict[str, Any]:
    """The home's diagnostics."""
    data: dict[str, Any] = {
        "entry": {
            "data": dict(entry.data),
            "options": dict(entry.options),
            "subentries": {
                subentry_id: {
                    "type": sub.subentry_type,
                    "title": sub.title,
                    "data": dict(sub.data),
                }
                for subentry_id, sub in entry.subentries.items()
            },
        },
    }
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is not None:
        data["enabled"] = coordinator.enabled
        data["price_fallback"] = coordinator.price_fallback
        data["zones"] = {
            zone_id: _zone(zone) for zone_id, zone in coordinator.zones.items()
        }
        data["windows"] = coordinator.windows.to_dict()
        data["prev_modes"] = dict(coordinator.windows.prev_modes)
        data["monitor"] = coordinator.monitor.to_dict()
    return async_redact_data(data, TO_REDACT)


def _zone(zone: ZoneRuntime) -> dict[str, Any]:
    return {
        "name": zone.name,
        "status": zone.status.value,
        "last_error": zone.last_error,
        "shadow": zone.shadow,
        "pause_until": None if zone.pause_until is None else zone.pause_until.isoformat(),
        "held_off": zone.held_off,
        "climate_swapped_at": (
            None if zone.climate_swapped_at is None else zone.climate_swapped_at.isoformat()
        ),
        "params": _params(zone.params),
        "hparams": _params(zone.hparams),
        "plan": _plan(zone.plan, zone.rh_pred),
        "plan_history": [dict(row) for row in zone.plan_history],
    }


def _params(params: ThermalParams | HumidityParams | None) -> dict[str, Any] | None:
    if params is None:
        return None
    return {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in asdict(params).items()
    }


def _plan(plan: Plan | None, rh_pred: list[float | None]) -> dict[str, Any] | None:
    if plan is None:
        return None
    return {
        "low": plan.low,
        "high": plan.high,
        "hvac_mode": plan.hvac_mode,
        "reason": plan.reason,
        "cost": plan.cost,
        "feasible": plan.feasible,
        "margin": plan.margin,
        "steps": plan_rows(plan, rh_pred),
    }

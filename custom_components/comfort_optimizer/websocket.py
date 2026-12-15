"""Websocket commands used by the dashboard (the live controls and zone cards).

Commands (all need an administrator, except `get`):

* `comfort_optimizer/get` `{entry_id?}`: the homes, their zones, their
  effective comfort settings, the entity ids of their entities and the
  defaults of a new zone (`zone_defaults`).
* `comfort_optimizer/update_home` `{entry_id, values}`
* `comfort_optimizer/add_zone` `{entry_id, data}`
* `comfort_optimizer/update_zone` `{entry_id, zone_id, data}`
* `comfort_optimizer/remove_zone` `{entry_id, zone_id}`

Comfort values (and the notification switches) go through live.py and are
applied without a reload. Every other key is validated with the same rules,
and the same error keys, as the dialogs (validation.py), then written to the
config entry or zone subentry, whose update listener reloads the home. After
such a structural change the event `lovelace_updated` is fired, so open
strategy dashboards regenerate.

Entity keys in the `entities` / `home_entities` maps. They are read from the
entity registry (the unique id is `{entry_id}_home_{key}` for the home and
`{entry_id}_{zone_id}_{key}` for a zone), so the maps hold exactly the
entities that exist. At the time of writing:

* home: `enabled`, `windows_open`, `window_suggestions`, `windows_favorable`,
  `cost_today`, `saved_today`, `minutes_outside_today`, `minutes_outside_month`,
  the numbers `max_temp`, `min_temp_awake`, `min_temp_asleep`,
  `humidity_goal`, `unocc_max_temp`, `unocc_min_temp`, and the times
  `sleep_start`, `sleep_end`, `quiet_start`, `quiet_end`.
* zone: `status`, `reason`, `target_low`, `target_high`, `model_error`,
  `cost_today`, `saved_today`, `minutes_outside_today`,
  `minutes_outside_month`, `shadow_mode`, `comfort_alerts`, the buttons
  `resume`, `reset_learning`, `relearn_baseline`, `reset_overrides`, the same
  numbers as the home, and the times `sleep_start`, `sleep_end`.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import time
import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.components.lovelace.const import DOMAIN as LOVELACE_DOMAIN
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    COMFORT_FIELDS,
    CONF_CLIMATE,
    CONF_COMFORT_ALERTS,
    CONF_HUMIDITY_SENSORS,
    CONF_NAME,
    CONF_NOTIFY_MODE,
    CONF_OCCUPANCY_SENSORS,
    CONF_OVERRIDES,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_RATE_PERIODS,
    CONF_TEMP_SENSORS,
    CONF_UNIT,
    CONF_WEATHER,
    CONF_WINDOW_SENSORS,
    CONF_WINDOW_SUGGESTIONS,
    DOMAIN,
    MIN_GAP_LIMIT_F,
    PRICE_MODE_SCHEDULE,
    SUBENTRY_ZONE,
)
from .core.comfort import temp_delta
from .live import (
    get_zone,
    merged_overrides,
    require_loaded,
    async_set_home_flags,
    async_set_home_values,
    async_set_zone_flags,
    async_set_zone_values,
)
from .settings import home_settings, zone_settings
from .validation import (
    HOME_KEYS,
    HOME_REQUIRED_KEYS,
    ZONE_KEYS,
    ZONE_REQUIRED_KEYS,
    InvalidValue,
    check_values,
    comfort_from_input,
    comfort_selector,
    empty_home,
    home_selectors,
    is_set,
    validate_home,
    validate_zone,
    zone_defaults,
    zone_selectors,
    zone_with_invalid_overrides,
)

_LOGGER = logging.getLogger(__name__)

EVENT_LOVELACE_UPDATED = "lovelace_updated"
# hass.data key: ids of the homes whose structural change is waiting for its
# reload, so that the dashboard is refreshed once the reload has finished.
_PENDING_REFRESH = f"{DOMAIN}_pending_refresh"
# Home and zone keys that only an administrator is shown.
_PRIVATE_KEYS = ("notify_services", "notify_script", "people", "hands_off")

_HOME_FIELDS = (*HOME_KEYS, *COMFORT_FIELDS, CONF_WINDOW_SUGGESTIONS)
_ZONE_FIELDS = (*ZONE_KEYS, *COMFORT_FIELDS, CONF_COMFORT_ALERTS)
# Add and update commands for the zone's list-valued keys.
_ZONE_LISTS = (
    CONF_TEMP_SENSORS,
    CONF_HUMIDITY_SENSORS,
    CONF_WINDOW_SENSORS,
    CONF_OCCUPANCY_SENSORS,
)
# Home keys that are never blanked to None.
_HOME_KEPT = (CONF_PRICE_MODE, CONF_NOTIFY_MODE)


class _Rejected(Exception):
    """A command that is refused, with the error to send."""

    def __init__(
        self,
        key: str,
        code: str = "invalid",
        placeholders: dict[str, str] | None = None,
    ) -> None:
        super().__init__(key)
        self.key = key
        self.code = code
        self.placeholders = placeholders


@callback
def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Register the commands (registering again just replaces them)."""
    websocket_api.async_register_command(hass, ws_get)
    websocket_api.async_register_command(hass, ws_update_home)
    websocket_api.async_register_command(hass, ws_add_zone)
    websocket_api.async_register_command(hass, ws_update_zone)
    websocket_api.async_register_command(hass, ws_remove_zone)


def _send_rejected(
    connection: websocket_api.ActiveConnection, msg_id: int, err: _Rejected
) -> None:
    connection.send_error(
        msg_id,
        err.code,
        err.key,
        translation_key=err.key,
        translation_domain=DOMAIN,
        translation_placeholders=err.placeholders,
    )


def _bad_value(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    """A value of the wrong type got past the schema (a number, a time)."""
    connection.send_error(msg_id, "invalid_format", "A value has the wrong type")


def _entry(hass: HomeAssistant, entry_id: str) -> ConfigEntry:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise _Rejected("entry_not_found", "not_found")
    return entry


def _zone(entry: ConfigEntry, zone_id: str) -> ConfigSubentry:
    try:
        return get_zone(entry, zone_id)
    except ServiceValidationError:
        raise _Rejected("zone_not_found", "not_found") from None


def _json_comfort(settings: Any) -> dict[str, Any]:
    """Comfort settings as JSON values (times as "HH:MM:SS")."""
    return {
        name: value.strftime("%H:%M:%S") if isinstance(value, time) else value
        for name, value in asdict(settings).items()
    }


def _visible(config: Any, admin: bool) -> dict[str, Any]:
    """The stored config; without the notification targets and people for others."""
    return {k: v for k, v in config.items() if admin or k not in _PRIVATE_KEYS}


def _entities(
    registry: er.EntityRegistry, entry: ConfigEntry
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """The entity ids by key: the home's, and each zone's by zone id."""
    home: dict[str, str] = {}
    zones: dict[str, dict[str, str]] = {zone_id: {} for zone_id in entry.subentries}
    home_prefix = f"{entry.entry_id}_home_"
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        unique_id = item.unique_id
        if unique_id.startswith(home_prefix):
            home[unique_id[len(home_prefix) :]] = item.entity_id
            continue
        for zone_id, mapping in zones.items():
            prefix = f"{entry.entry_id}_{zone_id}_"
            if unique_id.startswith(prefix):
                mapping[unique_id[len(prefix) :]] = item.entity_id
                break
    return home, zones


def _describe(hass: HomeAssistant, entry: ConfigEntry, admin: bool) -> dict[str, Any]:
    devices = dr.async_get(hass)
    home_entities, zone_entities = _entities(er.async_get(hass), entry)
    unit = entry.data[CONF_UNIT]
    home = home_settings(entry.options, unit)
    home_device = devices.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    zones = []
    for zone_id, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_ZONE:
            continue
        # A zone's device links to the home's (via_device_id); look it up as a
        # main device, then as a child device in case HA files it there.
        zone_identifier = (DOMAIN, f"{entry.entry_id}_{zone_id}")
        device = devices.async_get_device_by_identifier(
            zone_identifier, entry.entry_id
        ) or devices.async_get_child_device_by_identifier(
            zone_identifier, entry.entry_id
        )
        zones.append(
            {
                "zone_id": zone_id,
                "title": subentry.title,
                "data": _visible(subentry.data, admin),
                "effective": _json_comfort(
                    zone_settings(home, subentry.data.get(CONF_OVERRIDES) or {})
                ),
                "device_id": None if device is None else device.id,
                "entities": zone_entities.get(zone_id, {}),
            }
        )
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "unit": unit,
        "home": _visible(entry.options, admin),
        "home_device_id": None if home_device is None else home_device.id,
        "home_entities": home_entities,
        "zones": zones,
        # The keys of a stored zone, and the least min gap the dialog refuses.
        "zone_keys": list(ZONE_KEYS),
        "min_gap_limit": temp_delta(unit, MIN_GAP_LIMIT_F),
        # A new zone's settings, so the add-zone sheet starts where the dialog does.
        "zone_defaults": {
            key: value
            for key, value in zone_defaults(unit).items()
            if key != CONF_OVERRIDES
        },
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): "comfort_optimizer/get",
        vol.Optional("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_get(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The homes with their zones and entity ids (any user)."""
    try:
        if (entry_id := msg.get("entry_id")) is not None:
            entries = [_entry(hass, entry_id)]
        else:
            entries = hass.config_entries.async_entries(DOMAIN)
    except _Rejected as err:
        _send_rejected(connection, msg["id"], err)
        return
    admin = connection.user.is_admin
    described = []
    for entry in entries:
        try:
            described.append(_describe(hass, entry, admin))
        except Exception:  # noqa: BLE001 - one bad home must not fail the whole list
            _LOGGER.warning(
                "The settings of %s are invalid; not listed in full",
                entry.title,
                exc_info=True,
            )
            # Such an entry has no home or zones: the frontend must handle an
            # entry that is only {entry_id, title, error}.
            described.append(
                {
                    "entry_id": entry.entry_id,
                    "title": entry.title,
                    "error": "comfort_invalid",
                }
            )
    connection.send_result(msg["id"], {"entries": described})


def _live_error(err: ServiceValidationError) -> _Rejected:
    placeholders = err.translation_placeholders
    return _Rejected(err.translation_key or "comfort_invalid", "invalid", placeholders)


def _mark_refresh(hass: HomeAssistant, entry_id: str) -> bool:
    """Note that the reload of a structural change must refresh dashboards.

    Returns whether the home was already marked (by an earlier, still
    pending change), for `_restore_refresh`.
    """
    pending = hass.data.setdefault(_PENDING_REFRESH, set())
    was_marked = entry_id in pending
    pending.add(entry_id)
    return was_marked


def _restore_refresh(hass: HomeAssistant, entry_id: str, was_marked: bool) -> None:
    """Undo this call's mark (its write changed nothing); keep an earlier one."""
    if not was_marked:
        hass.data.get(_PENDING_REFRESH, set()).discard(entry_id)


@callback
def async_fire_pending_refresh(hass: HomeAssistant, entry_id: str) -> None:
    """Make open strategy dashboards regenerate, if a structural change asked for it.

    Called at the end of the home's setup, so that the entities the change
    created exist when the dashboards ask for them. Ordinary startups fire
    nothing.
    """
    pending = hass.data.get(_PENDING_REFRESH)
    if pending and entry_id in pending:
        pending.discard(entry_id)
        # The frontend reacts only to the event of the dashboard it shows
        # (None is the default one), so fire one per dashboard.
        lovelace = hass.data.get(LOVELACE_DOMAIN)
        dashboards = getattr(lovelace, "dashboards", None)
        url_paths = list(dashboards) if dashboards else [None]
        if None not in url_paths:
            url_paths.insert(0, None)
        for url_path in url_paths:
            hass.bus.async_fire(EVENT_LOVELACE_UPDATED, {"url_path": url_path})


def _require_loaded(entry: ConfigEntry) -> None:
    """Refuse a live change while the home is unloaded or reloading."""
    try:
        require_loaded(entry)
    except ServiceValidationError as err:
        raise _live_error(err) from None


def _require_bool_flags(flags: dict[str, Any]) -> None:
    if not all(isinstance(value, bool) for value in flags.values()):
        raise TypeError("a notification switch must be true or false")


def _check(
    selectors: dict[str, Any], values: dict[str, Any], required: tuple[str, ...]
) -> dict[str, Any]:
    """`values` checked with the dialogs' selectors (validation.check_values)."""
    try:
        return check_values(selectors, values, required)
    except InvalidValue as err:
        raise _Rejected("invalid_value", placeholders={"field": err.key}) from None


def _check_zone_values(
    unit: str, structural: dict[str, Any], comfort: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The submitted zone values checked with the dialog's selectors."""
    if structural.get(CONF_CLIMATE, "") is None:
        raise _Rejected("entity_not_found")
    checked = _check(
        {
            **zone_selectors(unit),
            **{name: comfort_selector(name, unit) for name in COMFORT_FIELDS},
        },
        {**structural, **comfort},
        ZONE_REQUIRED_KEYS,
    )
    return {k: checked[k] for k in structural}, {k: checked[k] for k in comfort}


def _clean_home_value(key: str, value: Any) -> Any:
    """`value` as the stored home form has it: a blank single value is None."""
    if key in _HOME_KEPT:
        return value
    if isinstance(value, list):
        return list(value)
    return value if is_set(value) else None


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "comfort_optimizer/update_home",
        vol.Required("entry_id"): str,
        vol.Required("values"): {vol.In(_HOME_FIELDS): object},
    }
)
@websocket_api.async_response
async def ws_update_home(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change the home's settings: comfort values live, the rest with a reload."""
    try:
        await _update_home(hass, _entry(hass, msg["entry_id"]), msg["values"])
    except _Rejected as err:
        _send_rejected(connection, msg["id"], err)
        return
    except (TypeError, ValueError, AttributeError):
        _bad_value(connection, msg["id"])
        return
    connection.send_result(msg["id"])


async def _update_home(
    hass: HomeAssistant, entry: ConfigEntry, values: dict[str, Any]
) -> None:
    flags = {k: values[k] for k in (CONF_WINDOW_SUGGESTIONS,) if k in values}
    comfort = {k: v for k, v in values.items() if k in COMFORT_FIELDS}
    structural = {
        k: _clean_home_value(k, v) for k, v in values.items() if k in HOME_KEYS
    }
    unit = entry.data[CONF_UNIT]
    # A home that is not loaded has no update listener to reload it, so a
    # change could not refresh the dashboards either.
    _require_loaded(entry)

    if not structural:
        # Everything is checked before the first write: no partial change.
        _require_bool_flags(flags)
        try:
            if comfort:
                await async_set_home_values(hass, entry, comfort)
            if flags:
                await async_set_home_flags(hass, entry, flags)
        except ServiceValidationError as err:
            raise _live_error(err) from None
        return

    stored = {**empty_home(), **entry.options}
    if structural.get(CONF_WEATHER, "") is None:
        raise _Rejected("entity_not_found")
    # The dialog's own rules for every submitted value; its stored form.
    _require_bool_flags(flags)
    checked = _check(
        {
            **home_selectors(hass, stored),
            **{name: comfort_selector(name, unit) for name in COMFORT_FIELDS},
        },
        {**structural, **comfort},
        HOME_REQUIRED_KEYS,
    )
    structural = {k: checked[k] for k in structural}
    comfort = {k: checked[k] for k in comfort}
    home = {**stored, **structural, **comfort_from_input(comfort)}
    for key in HOME_KEYS:
        if isinstance(home[key], list):
            home[key] = list(home[key])
    if not isinstance(home[CONF_WEATHER], str):
        raise _Rejected("entity_not_found")
    errors = validate_home(
        hass,
        unit,
        home,
        check_price_sensor=(
            home[CONF_PRICE_MODE] != stored[CONF_PRICE_MODE]
            or home[CONF_PRICE_SENSOR] != stored[CONF_PRICE_SENSOR]
        ),
    )
    if not errors and (
        home[CONF_PRICE_MODE] == PRICE_MODE_SCHEDULE and not home[CONF_RATE_PERIODS]
    ):
        errors["base"] = "rate_periods_required"
    if errors:
        raise _Rejected(next(iter(errors.values())))
    if (title := zone_with_invalid_overrides(entry, home, unit)) is not None:
        raise _Rejected("zone_overrides_invalid", placeholders={"zone": title})
    options = {
        **entry.options,
        **structural,
        **comfort_from_input(comfort),
        **flags,
    }
    was_marked = _mark_refresh(hass, entry.entry_id)
    if not hass.config_entries.async_update_entry(entry, options=options):
        _restore_refresh(hass, entry.entry_id, was_marked)


def _split_zone(data: dict[str, Any]) -> tuple[dict, dict, dict]:
    """The structural keys, the comfort overrides (None clears) and the flags."""
    structural = {k: v for k, v in data.items() if k in ZONE_KEYS}
    comfort = {k: v for k, v in data.items() if k in COMFORT_FIELDS}
    flags = {k: v for k, v in data.items() if k == CONF_COMFORT_ALERTS}
    if CONF_NAME in structural and isinstance(structural[CONF_NAME], str):
        structural[CONF_NAME] = structural[CONF_NAME].strip()
    for key, value in list(structural.items()):
        if isinstance(value, str) and key != CONF_NAME and not value:
            structural[key] = None
    return structural, comfort, flags


def _validate_zone(
    hass: HomeAssistant,
    entry: ConfigEntry,
    zone: dict[str, Any],
    own_id: str | None,
) -> None:
    unit = entry.data[CONF_UNIT]
    if not isinstance(zone[CONF_CLIMATE], str):
        raise _Rejected("entity_not_found")
    errors = validate_zone(hass, unit, zone, entry, own_id)
    if errors:
        raise _Rejected(next(iter(errors.values())))
    try:
        zone_settings(home_settings(entry.options, unit), zone[CONF_OVERRIDES])
    except ValueError:
        raise _Rejected("comfort_invalid") from None


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "comfort_optimizer/add_zone",
        vol.Required("entry_id"): str,
        vol.Required("data"): {vol.In(_ZONE_FIELDS): object},
    }
)
@websocket_api.async_response
async def ws_add_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Add a zone to the home."""
    try:
        entry = _entry(hass, msg["entry_id"])
        _require_loaded(entry)
        structural, comfort, flags = _split_zone(msg["data"])
        _require_bool_flags(flags)
        structural, comfort = _check_zone_values(
            entry.data[CONF_UNIT], structural, comfort
        )
        zone = {
            **dict.fromkeys(ZONE_KEYS),
            **zone_defaults(entry.data[CONF_UNIT]),
            **structural,
        }
        for key in _ZONE_LISTS:
            zone[key] = list(zone[key] or [])
        zone[CONF_NAME] = zone[CONF_NAME] or ""
        zone[CONF_OVERRIDES] = comfort_from_input(comfort)
        _validate_zone(hass, entry, zone, None)
        if flags:
            zone.update(flags)
    except _Rejected as err:
        _send_rejected(connection, msg["id"], err)
        return
    except (TypeError, ValueError, AttributeError):
        _bad_value(connection, msg["id"])
        return
    subentry = ConfigSubentry(
        data=zone, subentry_type=SUBENTRY_ZONE, title=zone[CONF_NAME], unique_id=None
    )
    _mark_refresh(hass, entry.entry_id)
    hass.config_entries.async_add_subentry(entry, subentry)
    connection.send_result(msg["id"], {"zone_id": subentry.subentry_id})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "comfort_optimizer/update_zone",
        vol.Required("entry_id"): str,
        vol.Required("zone_id"): str,
        vol.Required("data"): {vol.In(_ZONE_FIELDS): object},
    }
)
@websocket_api.async_response
async def ws_update_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Change a zone: comfort overrides live, the rest with a reload."""
    try:
        entry = _entry(hass, msg["entry_id"])
        subentry = _zone(entry, msg["zone_id"])
        _require_loaded(entry)
        structural, comfort, flags = _split_zone(msg["data"])
        # Everything is checked before the first write: no partial change.
        _require_bool_flags(flags)
        if not structural:
            try:
                if comfort:
                    await async_set_zone_values(
                        hass, entry, subentry.subentry_id, comfort
                    )
                if flags:
                    await async_set_zone_flags(hass, entry, subentry.subentry_id, flags)
            except ServiceValidationError as err:
                raise _live_error(err) from None
            connection.send_result(msg["id"])
            return
        structural, comfort = _check_zone_values(
            entry.data[CONF_UNIT], structural, comfort
        )
        overrides = merged_overrides(subentry.data.get(CONF_OVERRIDES), comfort)
        zone = {
            **subentry.data,
            **structural,
            CONF_OVERRIDES: overrides,
            **flags,
        }
        _validate_zone(hass, entry, zone, subentry.subentry_id)
    except _Rejected as err:
        _send_rejected(connection, msg["id"], err)
        return
    except (TypeError, ValueError, AttributeError):
        _bad_value(connection, msg["id"])
        return
    was_marked = _mark_refresh(hass, entry.entry_id)
    if not hass.config_entries.async_update_subentry(
        entry, subentry, title=zone[CONF_NAME], data=zone
    ):
        _restore_refresh(hass, entry.entry_id, was_marked)
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "comfort_optimizer/remove_zone",
        vol.Required("entry_id"): str,
        vol.Required("zone_id"): str,
    }
)
@websocket_api.async_response
async def ws_remove_zone(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Remove a zone from the home."""
    try:
        entry = _entry(hass, msg["entry_id"])
        _zone(entry, msg["zone_id"])
        _require_loaded(entry)
    except _Rejected as err:
        _send_rejected(connection, msg["id"], err)
        return
    _mark_refresh(hass, entry.entry_id)
    hass.config_entries.async_remove_subentry(entry, msg["zone_id"])
    connection.send_result(msg["id"])

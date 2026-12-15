"""Changing comfort values of a running home without reloading it.

Every way of changing a comfort value live (websocket commands, entities)
goes through these functions: they validate with the same rules as the
dialogs, write the config entry or zone subentry, and apply the result to the
running coordinator and zones in place. The entry's update listener reloads
the home for any other change, so the write here marks itself in
`coordinator.skip_reload` to be skipped by exactly that one reload.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from .const import (
    COMFORT_FIELDS,
    CONF_COMFORT_ALERTS,
    CONF_OVERRIDES,
    CONF_WINDOW_SUGGESTIONS,
    DOMAIN,
    SUBENTRY_ZONE,
)
from .coordinator import HomeCoordinator
from .settings import home_settings, zone_settings
from .validation import comfort_from_input, zone_with_invalid_overrides


HOME_FLAGS = (CONF_WINDOW_SUGGESTIONS,)
ZONE_FLAGS = (CONF_COMFORT_ALERTS,)


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def require_loaded(entry: ConfigEntry) -> None:
    """Refuse a change while the home is unloaded or reloading."""
    if entry.state is not ConfigEntryState.LOADED:
        raise _error("not_loaded")


def _coordinator(entry: ConfigEntry) -> HomeCoordinator:
    """The running coordinator of `entry`; refuses an unloaded or reloading home."""
    require_loaded(entry)
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is None:
        raise _error("not_loaded")
    return coordinator


def get_zone(entry: ConfigEntry, zone_id: str) -> ConfigSubentry:
    """The zone subentry `zone_id` of `entry`, or a zone_not_found error."""
    subentry = entry.subentries.get(zone_id)
    if subentry is None or subentry.subentry_type != SUBENTRY_ZONE:
        raise _error("zone_not_found")
    return subentry


def _write(coordinator: HomeCoordinator, write: Callable[[], bool]) -> None:
    """Run `write`, a config entry update, so that its reload is skipped.

    The mark is made before the write because the listener may run inside it.
    A write that changes nothing fires no listener, and one that raises never
    got that far, so in both cases the mark is taken back: it must not stay
    set to swallow a later, genuine reload. Each write adds its own mark
    (a count, not a flag), so writes that follow each other before their
    listeners have run each skip exactly one reload.
    """
    coordinator.skip_reload += 1
    try:
        changed = write()
    except BaseException:
        coordinator.skip_reload -= 1
        raise
    if not changed:
        coordinator.skip_reload -= 1


async def async_set_home_values(
    hass: HomeAssistant, entry: ConfigEntry, values: Mapping[str, Any]
) -> None:
    """Set home comfort values (a time as datetime.time), applying them at once."""
    coordinator = _coordinator(entry)
    options = {**entry.options, **comfort_from_input(values)}
    home = {**options, **entry.data}
    try:
        home_settings(home, coordinator.unit)
    except ValueError:
        raise _error("comfort_invalid") from None
    if (title := zone_with_invalid_overrides(entry, home, coordinator.unit)) is not None:
        raise _error("zone_overrides_invalid", zone=title)
    _write(coordinator, lambda: hass.config_entries.async_update_entry(entry, options=options))
    await coordinator.async_apply_settings()


def merged_overrides(
    current: Mapping[str, Any] | None, values: Mapping[str, Any | None]
) -> dict[str, Any]:
    """`current` overrides with `values` applied; a value of None clears that override."""
    overrides = dict(current or {})
    for name, value in values.items():
        if value is None:
            # None clears an override; a name that is not a comfort field has
            # none to clear (and is never stored), so it is ignored.
            if name in COMFORT_FIELDS:
                overrides.pop(name, None)
        else:
            overrides.update(comfort_from_input({name: value}))
    return overrides


async def async_set_zone_values(
    hass: HomeAssistant,
    entry: ConfigEntry,
    zone_id: str,
    values: Mapping[str, Any | None],
) -> None:
    """Set a zone's comfort overrides; a value of None clears that override."""
    coordinator = _coordinator(entry)
    subentry = get_zone(entry, zone_id)
    overrides = merged_overrides(subentry.data.get(CONF_OVERRIDES), values)
    await _async_write_overrides(hass, entry, coordinator, subentry, overrides)


async def async_reset_zone(hass: HomeAssistant, entry: ConfigEntry, zone_id: str) -> None:
    """Clear all of a zone's comfort overrides."""
    coordinator = _coordinator(entry)
    await _async_write_overrides(hass, entry, coordinator, get_zone(entry, zone_id), {})


async def async_set_home_flags(
    hass: HomeAssistant, entry: ConfigEntry, flags: Mapping[str, bool]
) -> None:
    """Set the home's notification switches (Window suggestions), applied at once.

    A name that is not a home flag is ignored (and never stored).
    """
    coordinator = _coordinator(entry)
    options = {
        **entry.options,
        **{name: bool(value) for name, value in flags.items() if name in HOME_FLAGS},
    }
    _write(coordinator, lambda: hass.config_entries.async_update_entry(entry, options=options))
    await coordinator.async_apply_settings()


async def async_set_zone_flags(
    hass: HomeAssistant, entry: ConfigEntry, zone_id: str, flags: Mapping[str, bool]
) -> None:
    """Set a zone's notification switches (Comfort alerts), applied at once.

    A name that is not a zone flag is ignored (and never stored).
    """
    coordinator = _coordinator(entry)
    subentry = get_zone(entry, zone_id)
    data = {
        **subentry.data,
        **{name: bool(value) for name, value in flags.items() if name in ZONE_FLAGS},
    }
    _write(
        coordinator,
        lambda: hass.config_entries.async_update_subentry(entry, subentry, data=data),
    )
    await coordinator.async_apply_settings()


async def _async_write_overrides(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: HomeCoordinator,
    subentry: ConfigSubentry,
    overrides: dict[str, Any],
) -> None:
    try:
        zone_settings(coordinator.settings, overrides)
    except ValueError:
        raise _error("comfort_invalid") from None
    data = {**subentry.data, CONF_OVERRIDES: overrides}
    _write(
        coordinator,
        lambda: hass.config_entries.async_update_subentry(entry, subentry, data=data),
    )
    await coordinator.async_apply_settings()

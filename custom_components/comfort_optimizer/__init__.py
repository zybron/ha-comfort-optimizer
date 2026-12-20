"""The Comfort Optimizer integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import HomeCoordinator
from .entity import async_register_home_device
from .frontend import (
    async_register_resource,
    async_register_static_path,
    async_unregister_resource,
)
from .notices import EVENT_NOTIFICATION_ACTION, HomeNotifier, action_listener
from .store import async_remove_home_stores
from .websocket import async_fire_pending_refresh, async_register_websocket_commands

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]

type ComfortConfigEntry = ConfigEntry[HomeCoordinator]

# Set up from config entries only; async_setup just registers the dashboard.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the websocket commands and the dashboard files (once).

    The homes are set up per entry.
    """
    async_register_websocket_commands(hass)
    await async_register_static_path(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ComfortConfigEntry) -> bool:
    """Set up the home from its config entry.

    The stores are loaded here; the first cycle, and seeding zones with under
    2 days of samples, wait until Home Assistant has started.
    """
    await async_register_resource(hass)
    coordinator = HomeCoordinator(hass, entry)
    coordinator.notifier = HomeNotifier(hass, entry, coordinator)
    await coordinator.async_setup()
    entry.runtime_data = coordinator
    coordinator.home_device_id = async_register_home_device(hass, entry)
    entry.async_on_unload(
        hass.bus.async_listen(
            EVENT_NOTIFICATION_ACTION, action_listener(hass, entry, coordinator)
        )
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Options changes and zone (subentry) additions, edits and removals all
    # fire the update listeners; reload so they take effect.
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    # A structural change made through the dashboard is now fully in place.
    async_fire_pending_refresh(hass, entry.entry_id)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ComfortConfigEntry) -> bool:
    """Unload the home, leaving every zone it controls on its safe band."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded


async def _async_reload_entry(hass: HomeAssistant, entry: ComfortConfigEntry) -> None:
    """Reload the home after its config changed.

    The one change event of each in-place comfort write (see live.py) is
    skipped: that write is applied without a reload.
    """
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is not None and coordinator.skip_reload > 0:
        coordinator.skip_reload -= 1
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ComfortConfigEntry) -> None:
    """Delete the stored data of the home and all its zones.

    With the last home gone, the dashboard bundle is no longer needed.
    """
    await async_remove_home_stores(hass, entry.entry_id, list(entry.subentries))
    others = [
        other
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id
    ]
    if not others:
        await async_unregister_resource(hass)

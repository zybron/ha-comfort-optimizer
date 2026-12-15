"""Serves the dashboard bundle and registers it as a Lovelace resource.

The bundle (`www/comfort-optimizer.js`, built from `ts/`) holds the dashboard
strategy and its cards. It is served at `/comfort_optimizer_files`. In storage
mode the integration adds it as a Lovelace resource, with the integration's
version in the URL so that a new version is fetched; in YAML mode it only logs
the line to add. The resource is removed again with the last config entry, but
only if this code added it: the id of the resource it created is kept in a
small store, so that this also holds across restarts.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import (
    CONF_RESOURCE_TYPE_WS,
    DOMAIN as LOVELACE_DOMAIN,
)
from homeassistant.components.lovelace.resources import ResourceYAMLCollection
from homeassistant.const import CONF_ID, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

URL_BASE = "/comfort_optimizer_files"
JS_FILE = "comfort-optimizer.js"
JS_PATH = f"{URL_BASE}/{JS_FILE}"
WWW_DIR = Path(__file__).parent / "www"

_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.frontend"
_RESOURCE_ID = "resource_id"
_LOCK = f"{DOMAIN}_frontend_lock"


def _lock(hass: HomeAssistant) -> asyncio.Lock:
    """One lock for both operations: homes are set up concurrently."""
    return hass.data.setdefault(_LOCK, asyncio.Lock())


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, _STORE_VERSION, _STORE_KEY)


def _is_ours(url: str) -> bool:
    """Whether a resource url is the bundle (with or without a version)."""
    return url.split("?", 1)[0] == JS_PATH


async def async_register_static_path(hass: HomeAssistant) -> None:
    """Serve the `www` directory (once; the directory holds only the bundle).

    A failure is logged and never stops the integration from setting up: the
    dashboard is not worth that.
    """
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(URL_BASE, str(WWW_DIR), cache_headers=False)]
        )
    except Exception:  # noqa: BLE001
        _LOGGER.warning("Could not serve the dashboard files", exc_info=True)


async def _async_resources(hass: HomeAssistant) -> Any | None:
    """The Lovelace resource collection, loaded; None if Lovelace is not set up."""
    lovelace = hass.data.get(LOVELACE_DOMAIN)
    resources = getattr(lovelace, "resources", None)
    if resources is None:
        return None
    if not resources.loaded:
        await resources.async_load()
        resources.loaded = True
    return resources


async def async_register_resource(hass: HomeAssistant) -> None:
    """Add (or bring up to date) the bundle in Lovelace's resources.

    Safe to call again for each config entry. A failure is logged and never
    stops the home from being set up: the dashboard is not worth that.
    """
    async with _lock(hass):
        try:
            await _async_register_resource(hass)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not register the dashboard resource", exc_info=True)


async def _async_register_resource(hass: HomeAssistant) -> None:
    resources = await _async_resources(hass)
    if resources is None:
        _LOGGER.debug("Lovelace is not set up; the dashboard bundle is not registered")
        return
    integration = await async_get_integration(hass, DOMAIN)
    url = f"{JS_PATH}?v={integration.version}"
    existing = [item for item in resources.async_items() if _is_ours(item[CONF_URL])]

    if isinstance(resources, ResourceYAMLCollection):
        if not existing:
            _LOGGER.warning(
                "The Comfort Optimizer dashboard can't be registered automatically "
                "because Lovelace resources are configured in YAML. Add this entry "
                "under the resources key of the lovelace section of your "
                'configuration:\n  - url: "%s"\n    type: module',
                url,
            )
        return

    if existing:
        # Deliberate (as Lock Code Manager does): a resource for our bundle's
        # path is brought to the current version even if the user added it,
        # because a stale version would load an old strategy against a newer
        # backend. It is only ever removed if we created it (see the store).
        item = existing[0]
        if item[CONF_URL] != url:
            await resources.async_update_item(item[CONF_ID], {CONF_URL: url})
            _LOGGER.debug("Updated the dashboard resource to %s", url)
        return

    created = await resources.async_create_item(
        {CONF_RESOURCE_TYPE_WS: "module", CONF_URL: url}
    )
    try:
        await _store(hass).async_save({_RESOURCE_ID: created[CONF_ID]})
    except Exception:  # noqa: BLE001
        # Without the record the resource could never be removed: undo it.
        _LOGGER.warning(
            "Could not record the dashboard resource; not registering it",
            exc_info=True,
        )
        await resources.async_delete_item(created[CONF_ID])
        return
    _LOGGER.debug("Registered the dashboard resource %s", url)


async def async_unregister_resource(hass: HomeAssistant) -> None:
    """Remove the bundle from Lovelace's resources, if this code added it."""
    async with _lock(hass):
        try:
            await _async_unregister_resource(hass)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Could not remove the dashboard resource", exc_info=True)


async def _async_unregister_resource(hass: HomeAssistant) -> None:
    store = _store(hass)
    stored = await store.async_load()
    if not stored or _RESOURCE_ID not in stored:
        return
    resources = await _async_resources(hass)
    if resources is None or isinstance(resources, ResourceYAMLCollection):
        # Lovelace is gone, or now configured in YAML: nothing to remove.
        await store.async_remove()
        return
    resource_id = stored[_RESOURCE_ID]
    if any(item.get(CONF_ID) == resource_id for item in resources.async_items()):
        await resources.async_delete_item(resource_id)
        _LOGGER.debug("Removed the dashboard resource")
    await store.async_remove()

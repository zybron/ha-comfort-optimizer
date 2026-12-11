"""The window notices: their copy, their buttons and their delivery.

`HomeNotifier` is the coordinator's `WindowNotifier`: it turns a window
machine action (notify_open, notify_close n, notify_forgotten) into a notice
and sends it through the home's notify script or notify services
(`async_notify`). Button presses arrive as `mobile_app_notification_action`
events with the action `COMFORT_OPT_<KIND>_<entry_id>` (`action_listener`).

All copy is plain ASCII. A failed delivery is logged and never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Literal

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback

from .const import (
    CONF_NOTIFY_MODE,
    CONF_NOTIFY_SCRIPT,
    CONF_NOTIFY_SERVICES,
    CONF_PEOPLE,
    CONF_WINDOW_SUGGESTIONS,
    NOTIFY_MODE_SERVICES,
)
from .core.windows import (
    NOTIFY_CLOSE_NAME,
    NOTIFY_FORGOTTEN,
    NOTIFY_OPEN,
    USER_CLOSED,
    USER_NOT_NOW,
    USER_OPENED,
    Action,
)
from .textutil import ascii_text

if TYPE_CHECKING:
    from .coordinator import HomeCoordinator

_LOGGER = logging.getLogger(__name__)

EVENT_NOTIFICATION_ACTION = "mobile_app_notification_action"
ACTION_PREFIX = "COMFORT_OPT_"
type ButtonKind = Literal["open", "close"]
type UserAction = Literal["OPENED", "CLOSED", "NOT_NOW"]
# Matched by prefix; the suffix must be the entry id exactly.
_USER_ACTIONS: tuple[UserAction, ...] = ("NOT_NOW", "OPENED", "CLOSED")

TITLE_OPEN = "Open the windows"
TITLE_CLOSE = "Close the windows"
TITLE_FORGOTTEN = "Windows still marked open"
REMINDER_PREFIX = "Reminder: "
_OPEN_LEAD = "Outside air will help right now"
_OPEN_TAIL = "Open the windows and sliders, and tap I opened them so the AC pauses."
_CLOSE_LEAD = "Time to close the windows and sliders"
_CLOSE_TAIL = "Tap I closed them to turn the AC back on."
# Sensor mode: no buttons, the contact sensors decide.
_OPEN_TAIL_SENSORS = "Open the windows and sliders and the AC pauses on its own."
_CLOSE_TAIL_SENSORS = "The AC turns back on once they are closed."
MESSAGE_FORGOTTEN = (
    "The house is still marked open. If the windows are closed, tap I closed them. "
    "Control resumes automatically at 11:30 PM."
)
MESSAGE_FORGOTTEN_SENSORS = (
    "The house is still marked open and the window sensors are not reporting. "
    "Control resumes automatically at 11:30 PM."
)


# --- copy and buttons ---


def _lead(text: str, reason: str | None) -> str:
    """`text: reason`, or `text` alone without a reason."""
    return f"{text}: {reason}" if reason else text


def notice_text(
    action: Action, reason: str | None, *, sensors_mode: bool = False
) -> tuple[str, str, ButtonKind] | None:
    """(title, message, button kind) of a notice action; None for any other action.

    In sensor mode the copy says the sensors act, not a tap (there are no
    buttons). There the forgotten notice only goes out while no sensor state
    is known, so it says the sensors are not reporting.
    """
    if action == NOTIFY_OPEN:
        tail = _OPEN_TAIL_SENSORS if sensors_mode else _OPEN_TAIL
        return TITLE_OPEN, ascii_text(f"{_lead(_OPEN_LEAD, reason)}. {tail}"), "open"
    if action == NOTIFY_FORGOTTEN:
        message = MESSAGE_FORGOTTEN_SENSORS if sensors_mode else MESSAGE_FORGOTTEN
        return TITLE_FORGOTTEN, message, "close"
    if len(action) == 2 and action[0] == NOTIFY_CLOSE_NAME:
        prefix = REMINDER_PREFIX if action[1] else ""
        tail = _CLOSE_TAIL_SENSORS if sensors_mode else _CLOSE_TAIL
        message = f"{prefix}{_lead(_CLOSE_LEAD, reason)}. {tail}"
        return TITLE_CLOSE, ascii_text(message), "close"
    return None


def action_buttons(
    entry_id: str, kind: ButtonKind, *, sensors_mode: bool = False
) -> list[dict[str, str]]:
    """The notice's buttons; none in sensor mode, where the sensors decide."""
    if sensors_mode:
        return []
    if kind == "open":
        return [
            {"action": f"{ACTION_PREFIX}{USER_OPENED}_{entry_id}", "title": "I opened them"},
            {"action": f"{ACTION_PREFIX}{USER_NOT_NOW}_{entry_id}", "title": "Not now"},
        ]
    return [{"action": f"{ACTION_PREFIX}{USER_CLOSED}_{entry_id}", "title": "I closed them"}]


# --- delivery ---


async def async_notify(
    hass: HomeAssistant,
    home_cfg: Mapping[str, Any],
    title: str,
    message: str,
    actions: list[dict[str, str]] | None,
) -> None:
    """Send a notice through the notify script or each notify service. Never raises."""
    actions = list(actions or [])
    if home_cfg.get(CONF_NOTIFY_MODE) == NOTIFY_MODE_SERVICES:
        services = list(home_cfg.get(CONF_NOTIFY_SERVICES) or [])
        if not services:
            _LOGGER.debug("No notify services are set; window notice not sent: %s", title)
            return
        data: dict[str, Any] = {"title": title, "message": message}
        if actions:
            data["data"] = {"actions": actions}
        for service in services:
            await _async_call_service(hass, service, data)
        return
    script = home_cfg.get(CONF_NOTIFY_SCRIPT)
    if not script:
        _LOGGER.debug("No notify script is set; window notice not sent: %s", title)
        return
    if hass.states.get(script) is None:
        _LOGGER.warning("The notify script %s was not found; window notice not sent", script)
        return
    variables = {
        "people": list(home_cfg.get(CONF_PEOPLE) or []),
        "presence_filter": "home",
        "title": title,
        "message": message,
        "actions": actions,
    }
    try:
        await hass.services.async_call(
            "script", "turn_on", {"entity_id": script, "variables": variables}, blocking=True
        )
    except Exception as err:  # noqa: BLE001 - a failed notice never breaks control
        _LOGGER.warning("Could not send the window notice through %s: %s", script, err)


async def _async_call_service(hass: HomeAssistant, service: Any, data: dict[str, Any]) -> None:
    """Call one full service name ("notify.x"); an invalid name or failure only warns."""
    domain, _, name = service.partition(".") if isinstance(service, str) else ("", "", "")
    if not domain or not name:
        _LOGGER.warning("Skipping the invalid notify service %r", service)
        return
    try:
        await hass.services.async_call(domain, name, data, blocking=True)
    except Exception as err:  # noqa: BLE001 - one service never stops the others
        _LOGGER.warning("Could not send the window notice through %s: %s", service, err)


class HomeNotifier:
    """The coordinator's WindowNotifier: sends the notices of one home."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, coordinator: HomeCoordinator
    ) -> None:
        self._hass = hass
        self._entry_id = entry.entry_id
        self._coordinator = coordinator

    async def async_window_action(self, action: Action, reason: str | None) -> None:
        """Send the notice for `action`; buttons only without window sensors.

        None at all while Window suggestions is off; the window machine and
        the HVAC pause are not affected by it.
        """
        if not self._coordinator.home_cfg.get(CONF_WINDOW_SUGGESTIONS, True):
            return
        sensors_mode = self._coordinator.sensors_mode
        text = notice_text(action, reason, sensors_mode=sensors_mode)
        if text is None:
            _LOGGER.debug("No notice for window action %s", action)
            return
        title, message, kind = text
        buttons = action_buttons(self._entry_id, kind, sensors_mode=sensors_mode)
        await async_notify(self._hass, self._coordinator.home_cfg, title, message, buttons)


# --- buttons ---


def parse_action(action: Any, entry_id: str) -> UserAction | None:
    """The kind (OPENED, CLOSED, NOT_NOW) of this entry's button action, else None."""
    if not isinstance(action, str):
        return None
    for kind in _USER_ACTIONS:
        prefix = f"{ACTION_PREFIX}{kind}_"
        if action.startswith(prefix):
            return kind if action[len(prefix) :] == entry_id else None
    return None


def action_listener(
    hass: HomeAssistant, entry: ConfigEntry, coordinator: HomeCoordinator
) -> Callable[[Event], None]:
    """The `mobile_app_notification_action` listener of one home."""

    @callback
    def _async_on_action(event: Event) -> None:
        kind = parse_action(event.data.get("action"), entry.entry_id)
        if kind is None:
            return
        entry.async_create_task(
            hass,
            coordinator.async_window_user_action(kind),
            f"comfort_optimizer window {kind}",
        )

    return _async_on_action

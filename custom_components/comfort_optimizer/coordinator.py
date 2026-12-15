"""The home coordinator: one cycle every 15 minutes for every zone of a home.

Each cycle (`_async_update_data`):

1. Read the home inputs: the outdoor temperature, the hourly forecast
   (cached 30 minutes; a covering point at now is synthesized, and the
   current outdoor temperature is carried flat if the forecast fails), and
   36 h of prices (flat 0.0 plus the `price_source_unavailable` issue when
   no price can be read).
2. Run every zone's cycle (see zone.py). Disabled or hands-off: no writes
   (but see `_async_resume_zones` for the windows closing while disabled).
3. The window advice and state machine; its actions go to the notifier
   (notices.HomeNotifier, installed at setup) and the climate actuators.
   The machine follows the home window sensors only (sensors mode). A
   zone's own window sensors pause only that zone: before the zones cycle,
   a zone whose own sensor is on is turned off, and once they are all off
   it resumes at the end of a cycle, unless the house is open (it then
   resumes with the house).
4. The comfort monitor (monitor.py) counts each zone's minutes outside its
   limits and sends the comfort alert; it also updates on every change of a
   zone's temperature or humidity entity, with no refresh.
5. Save the home state (with the monitor) when it changed: at once for a
   change that must survive a crash, after 30 s for monitor and cost churn.

The models are refitted daily at 03:30 local, and zones with under 2 days of
samples are seeded from the recorder once Home Assistant has started.
State changes of the price sensor, the weather entity, the occupancy and
window sensors and the hands-off entities request a (debounced) refresh.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Iterable
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AQI_SENSOR,
    CONF_COMFORT_ALERTS,
    CONF_HANDS_OFF,
    CONF_HOME_WINDOW_SENSORS,
    CONF_PEOPLE,
    CONF_PRICE_MODE,
    CONF_PRICE_SENSOR,
    CONF_UNIT,
    CONF_WEATHER,
    DOMAIN,
    PRICE_MODE_SENSOR,
    SUBENTRY_ZONE,
)
from .core.planner import MODE_HEAT_COOL
from .core.prices import price_series
from .core.types import ForecastPoint, PricePoint
from .core.windows import (
    PAUSE_HVAC,
    RESUME_HVAC,
    STATE_OPEN,
    Action,
    WindowMachine,
    close_reason,
    open_favorable,
)
from .inputs import (
    HORIZON_STEPS,
    STEP,
    ForecastCache,
    any_on,
    any_open,
    anyone_home,
    aqi_good,
    cover_now,
    dews_at,
    forecast_points,
    outdoor_now,
    price_points,
    step_floor,
    step_prices,
    temps_at,
    with_earlier,
)
from .monitor import ComfortMonitor, async_send_alert, reading_entities, zone_counting
from .settings import core_unit, home_settings
from .store import HomeStore, async_remove_zone_stores
from .zone import HomeInputs, ZoneRuntime, ZoneStatus, error_text

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(minutes=15)
ISSUE_PRICE_SOURCE = "price_source_unavailable"
REFIT_AT = (3, 30)
# Zone statuses that get no safe band at unload or when the home is disabled:
# not ours to write (hands-off), nothing to trust (stale), or the windows or
# the user's own setting are in force.
_NO_SAFE_ON_RELEASE = (
    ZoneStatus.HANDS_OFF,
    ZoneStatus.STALE_DATA,
    ZoneStatus.WINDOWS_OPEN,
    ZoneStatus.PAUSED_MANUAL,
)


class WindowNotifier(Protocol):
    """Sends the window notices (notices.HomeNotifier is the real one)."""

    async def async_window_action(self, action: Action, reason: str | None) -> None:
        """Send the notice for `action` (notify_open, notify_close n, notify_forgotten)."""


class LoggingWindowNotifier:
    """The fallback notifier: logs each notice at debug level."""

    async def async_window_action(self, action: Action, reason: str | None) -> None:
        _LOGGER.debug("Window notice %s (%s)", "/".join(map(str, action)), reason)


class HomeCoordinator(DataUpdateCoordinator[None]):
    """Runs the zones of one home.

    Attributes read by entities: `zones`, `windows`, `enabled`, `cost_today`,
    `minutes_outside_today`, `monitor` (`minutes(zone_id, "month")`),
    `favorable`, `favorable_reason`, `close_reason`, `forecast`,
    `forecast_fallback`, `prices`, `price_fallback`, `sensors_mode`,
    `home_device_id`.
    """

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.home_cfg: dict[str, Any] = {**entry.options, **entry.data}
        self.ha_unit: str = entry.data[CONF_UNIT]
        self.unit = core_unit(self.ha_unit)
        self.settings = home_settings(self.home_cfg, self.unit)
        self.zones: dict[str, ZoneRuntime] = {}
        # Update events of in-place comfort writes (live.py) not yet seen by
        # the entry's update listener, which skips the reload for each.
        self.skip_reload = 0
        self.windows = WindowMachine()
        self.enabled = True
        self.monitor = ComfortMonitor()
        self.favorable = False
        self.favorable_reason = ""
        self.close_reason: str | None = None
        self.forecast: list[ForecastPoint] = []
        self.forecast_fallback = False
        self.prices: list[float] = []
        self.price_fallback = False
        self.notifier: WindowNotifier = LoggingWindowNotifier()
        # The home device's registry id (set at setup, before the platforms).
        self.home_device_id: str | None = None
        self._store = HomeStore(hass, entry.entry_id)
        self._forecast = ForecastCache()
        self._price_points: list[PricePoint] = []
        # The price points sampled steps are priced from (see `with_earlier`).
        self._cost_points: list[PricePoint] = []
        self._price_issue = False
        self._lock = asyncio.Lock()
        self._started = False
        self._unloading = False
        # Seeding tasks still running (stopped at unload).
        self._seed_tasks: set[asyncio.Task[None]] = set()
        self._saved: dict[str, Any] | None = None
        # Control in the last cycle: regaining it makes every zone's next write urgent.
        self._prev_control = True
        # Set the moment control is lost (a hands-off entity turns on, or
        # disabling), so a loss shorter than a cycle is not missed; the next
        # cycle consumes it.
        self._control_lost = False

    @property
    def minutes_outside_today(self) -> int:
        """Minutes outside the comfort limits today, summed over the zones."""
        return self.monitor.minutes(None, "today")

    @property
    def cost_today(self) -> float:
        """The HVAC and dehumidifier cost so far today."""
        return self.monitor.cost_today

    @property
    def saved_today(self) -> float | None:
        """The zones' Est. saved today, summed over the zones with a baseline; None if none has."""
        saved = [s for z in self.zones.values() if (s := z.saved_today()) is not None]
        return sum(saved) if saved else None

    @property
    def sensors_mode(self) -> bool:
        """True when home window sensors, not the buttons, decide the window state.

        Zone window sensors pause only their own zone and do not count.
        """
        return bool(self._home_window_sensors())

    @property
    def control(self) -> bool:
        """True unless the home is disabled or a hands-off entity is on."""
        return self.enabled and not any_on(self.hass, self.home_cfg.get(CONF_HANDS_OFF) or [])

    async def async_apply_settings(self) -> None:
        """Apply changed comfort values, home and zone, without a reload.

        Reads them from the config entry (already written) and refreshes.
        The swap waits for a cycle in progress (which awaits climate calls
        half-way), so a cycle sees either the old or the new settings, never
        a mix. The lock is released before the refresh, which takes it itself.
        """
        entry = self.config_entry
        async with self._lock:
            # In place: the zones share this dict.
            self.home_cfg.clear()
            self.home_cfg.update({**entry.options, **entry.data})
            self.settings = home_settings(self.home_cfg, self.unit)
            for zone_id, zone in self.zones.items():
                if (subentry := entry.subentries.get(zone_id)) is not None:
                    zone.apply_settings(self.settings, subentry.data)
        # Every entity shows the new values now, not after the refresh below.
        self.async_update_listeners()
        await self.async_request_refresh()

    # --- setup and teardown ---

    async def async_setup(self) -> None:
        """Load the stores, build the zones and start listening."""
        entry = self.config_entry
        data = await self._store.async_load()
        zone_ids = [
            sid for sid, sub in entry.subentries.items() if sub.subentry_type == SUBENTRY_ZONE
        ]
        await self._async_remove_old_zones(data.get("zone_ids"), zone_ids)
        self._restore(data)
        self.monitor.retain(zone_ids)
        for zone_id in zone_ids:
            zone = ZoneRuntime(
                self.hass,
                entry.entry_id,
                zone_id,
                entry.subentries[zone_id].data,
                self.home_cfg,
                self.settings,
                self.unit,
                self.async_request_refresh,
                self._create_task,
                self._manual_allowed,
                self.monitor,
                self._async_shadow_release,
            )
            await zone.async_load()
            self.zones[zone_id] = zone
        await self._async_save(force=True)
        self._subscribe()

    async def _async_remove_old_zones(self, known: Any, live: list[str]) -> None:
        """Delete the stores of zones that are no longer subentries."""
        if not isinstance(known, list):
            return
        for zone_id in known:
            if isinstance(zone_id, str) and zone_id not in live:
                _LOGGER.debug("Removing the stored data of removed zone %s", zone_id)
                await async_remove_zone_stores(self.hass, self.config_entry.entry_id, zone_id)

    def _create_task(self, coro: Coroutine[Any, Any, None], name: str) -> None:
        """Run `coro` as a task of the config entry (awaited at unload)."""
        self.config_entry.async_create_task(self.hass, coro, name)

    def _manual_allowed(self) -> bool:
        """True if a zone may judge a climate change as manual right now.

        Live control, and no control loss since the last cycle (until that
        cycle's urgent writes, a difference is ours to correct, not a hand
        change).
        """
        return self.control and self._prev_control and not self._control_lost

    def _restore(self, data: dict[str, Any]) -> None:
        """Restore the home state; anything malformed gives its default.

        Malformed fields are named in one warning.
        """
        bad: list[str] = []
        saved_windows = data.get("windows")
        self.windows = WindowMachine.from_dict(saved_windows)
        fresh = WindowMachine().to_dict()
        if saved_windows not in (None, fresh) and self.windows.to_dict() == fresh:
            bad.append("windows")  # from_dict fell back to the fresh state
        enabled = data.get("enabled")
        self.enabled = enabled if isinstance(enabled, bool) else True
        if enabled is not None and not isinstance(enabled, bool):
            bad.append("enabled")
        if (saved_monitor := data.get("monitor")) is not None:
            monitor = ComfortMonitor.from_dict(saved_monitor)
            if monitor is None:
                bad.append("monitor")
            else:
                self.monitor = monitor
        if bad:
            _LOGGER.warning(
                "Some saved home state could not be read and was reset: %s", ", ".join(bad)
            )

    def _subscribe(self) -> None:
        entry = self.config_entry
        hass = self.hass
        # Keeps the 15-minute schedule running with or without entities.
        entry.async_on_unload(self.async_add_listener(lambda: None))
        if triggers := self._trigger_entities():
            entry.async_on_unload(
                async_track_state_change_event(hass, triggers, self._async_on_trigger)
            )
        for zone in self.zones.values():
            entry.async_on_unload(
                async_track_state_change_event(
                    hass, zone.sampler.entity_ids, self._zone_state_listener(zone)
                )
            )
        hour, minute = REFIT_AT
        entry.async_on_unload(
            async_track_time_change(hass, self._async_refit, hour=hour, minute=minute, second=0)
        )
        entry.async_on_unload(async_at_started(hass, self._async_started))

    def _trigger_entities(self) -> list[str]:
        cfg = self.home_cfg
        ids: list[str] = [cfg.get(CONF_WEATHER) or ""]
        if cfg.get(CONF_PRICE_MODE) == PRICE_MODE_SENSOR:
            ids.append(cfg.get(CONF_PRICE_SENSOR) or "")
        ids += self._home_window_sensors()
        ids += list(cfg.get(CONF_HANDS_OFF) or [])
        for zone in self.zones.values():
            ids += zone.occupancy_sensors
            ids += zone.window_sensors
        return list(dict.fromkeys(e for e in ids if e))

    def _home_window_sensors(self) -> list[str]:
        """The home window sensors: they alone drive the window machine."""
        return list(dict.fromkeys(self.home_cfg.get(CONF_HOME_WINDOW_SENSORS) or []))

    @callback
    def _async_on_trigger(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if (
            new is not None
            and new.state == STATE_ON
            and event.data["entity_id"] in (self.home_cfg.get(CONF_HANDS_OFF) or [])
        ):
            self._control_lost = True
        self.config_entry.async_create_task(
            self.hass, self.async_request_refresh(), "comfort_optimizer refresh"
        )

    def _zone_state_listener(
        self, zone: ZoneRuntime
    ) -> Callable[[Event[EventStateChangedData]], None]:
        """The state listener of one zone's role entities.

        A temperature or humidity change also updates the monitor at once
        (no refresh). Not before Home Assistant has started and the zone has
        cycled (a restart's first reports must not stop a restored incident),
        nor while a cycle runs, which updates the monitor itself.
        """
        readings = reading_entities(zone.cfg)

        @callback
        def _async_on_state(event: Event[EventStateChangedData]) -> None:
            zone.async_on_state(event)
            if (
                event.data["entity_id"] not in readings
                or event.data["new_state"] is None
                or not self._started
                or not zone.has_cycled
                or self._lock.locked()
                or self._unloading
            ):
                return
            now = dt_util.utcnow()
            zone.read_now(now)
            if self._monitor_zone(zone, now, self.control):
                self.config_entry.async_create_task(
                    self.hass, self._async_alert(zone), "comfort_optimizer comfort alert"
                )

        return _async_on_state

    def _monitor_zone(self, zone: ZoneRuntime, now: datetime, control: bool) -> bool:
        """Update the monitor for one zone; True: send its comfort alert. Never raises."""
        try:
            counting = zone_counting(zone, control, self._home_open())
            return self.monitor.update(
                now, zone.zone_id, zone.t_in, zone.rh_in, zone.limits_now, counting
            )
        except Exception:  # noqa: BLE001 - monitoring never breaks control
            _LOGGER.exception("Zone %s: the comfort monitor failed", zone.name)
            return False

    async def _async_monitor_zones(self, now: datetime, control: bool) -> None:
        """Update the monitor for every zone (once per cycle); send any alerts."""
        for zone in self.zones.values():
            if self._monitor_zone(zone, now, control):
                await self._async_alert(zone)

    async def _async_alert(self, zone: ZoneRuntime) -> None:
        # The zone's Comfort alerts switch; quiet hours do not apply (urgent).
        if zone.t_in is not None and zone.cfg.get(CONF_COMFORT_ALERTS, True):
            await async_send_alert(self.hass, self.home_cfg, zone.name, zone.t_in, self.unit)

    async def _async_started(self, _hass: HomeAssistant) -> None:
        """Home Assistant has started: seed what needs it, then run a cycle.

        Nothing while unloading: a seed started then would outlive the
        unload's stop of seeding.
        """
        if self._unloading:
            return
        self._started = True
        for zone in self.zones.values():
            if zone.needs_seed:
                zone.seeding = True
                task = self.config_entry.async_create_background_task(
                    self.hass, zone.async_seed(), f"comfort_optimizer seed {zone.zone_id}"
                )
                self._seed_tasks.add(task)
                task.add_done_callback(self._seed_tasks.discard)
        await self.async_refresh()

    async def async_unload(self) -> None:
        """Unloading: write the safe band where it is ours to write; save.

        Seeding still running is stopped first, so it cannot leave a save
        behind. Pending delayed saves are then written, so a reload loads the
        newest samples and state (and a removal right after finds nothing
        pending), and the Store objects leave the live registry.
        """
        self._unloading = True
        seeds, self._seed_tasks = self._seed_tasks, set()
        for task in seeds:
            task.cancel()
        if seeds:
            await asyncio.wait(seeds)
        for zone in self.zones.values():
            await zone.async_cancel_baseline()
        async with self._lock:
            now_local = dt_util.now()
            await self._async_release(now_local)
            await self._async_leave_window_zones(now_local)
            for zone in self.zones.values():
                await zone.async_save_state()
                await zone.async_flush()
            await self._async_save(force=True)
            for zone in self.zones.values():
                zone.release_store()
            self._store.release()

    async def _async_release(self, now_local: datetime) -> None:
        """Write the safe band once for every zone we leave in charge of itself.

        Zones that have not completed any cycle yet, zones turned off for the
        windows, and zones whose windows are open right now (perhaps opened
        since the last cycle) are left as they are.
        """
        home_open = self._home_open_or_unknown()
        for zone in self.zones.values():
            await self._async_release_zone(zone, now_local, home_open)

    def _home_open_or_unknown(self) -> bool:
        try:
            return self._home_open()
        except Exception:  # noqa: BLE001 - unknown counts as open: write nothing
            _LOGGER.exception("Could not read the window state")
            return True

    async def _async_release_zone(
        self, zone: ZoneRuntime, now_local: datetime, home_open: bool
    ) -> None:
        """Write one zone's safe band once, if we leave it in charge of itself."""
        if zone.shadow or zone.status in _NO_SAFE_ON_RELEASE or not zone.has_cycled:
            return
        if zone.zone_id in self.windows.prev_modes or zone.is_paused(now_local):
            return  # turned off for the windows, or paused for a manual change
        if home_open or zone.own_windows_open():
            return  # the windows opened since its last cycle
        try:
            await zone.async_write_safe(now_local)
        except Exception:  # noqa: BLE001 - one zone never stops the others
            _LOGGER.exception("Zone %s: could not write the safe band", zone.name)

    async def _async_shadow_release(self, zone: ZoneRuntime) -> None:
        """A zone is turning shadow on: leave its safe band once, as disabling does.

        Not while out of control, nor over open windows, a windows pause or
        a manual pause (the same skips as `_async_release`). The zone is
        still out of shadow when this runs.
        """
        async with self._lock:
            if self.control and not self._unloading:
                await self._async_release_zone(
                    zone, dt_util.now(), self._home_open_or_unknown()
                )

    async def _async_leave_window_zones(self, now_local: datetime) -> None:
        """Unloading (or removing the entry): hand back the zones off for the windows.

        `_async_release` skips them. Here each zone with a stored mode gets
        that mode back and the safe band once, as release gives the others,
        but only while its windows and the home positively read closed and
        no hands-off entity is on. Otherwise it is left off, with a warning
        naming the zone (its stored mode is kept for the next setup).
        """
        modes = self.windows.prev_modes
        if not modes:
            return
        try:
            hands_off = any_on(self.hass, self.home_cfg.get(CONF_HANDS_OFF) or [])
            home_closed = self.windows.state != STATE_OPEN and self._reads_closed(
                self._home_window_sensors()
            )
        except Exception:  # noqa: BLE001 - unknown counts as open: leave them off
            _LOGGER.exception("Could not read the window state")
            hands_off, home_closed = False, False
        for zone_id in list(modes):
            if (zone := self.zones.get(zone_id)) is None:
                continue
            if hands_off or not home_closed or not self._reads_closed(zone.window_sensors):
                _LOGGER.warning(
                    "Zone %s: its HVAC is left off for the windows (its mode before was %s)",
                    zone.name,
                    modes[zone_id],
                )
                continue
            await self._async_restore_zone(zone, modes.pop(zone_id), now_local)

    def _reads_closed(self, sensors: list[str]) -> bool:
        """True with no sensors, or once they positively read all closed."""
        return not sensors or any_open(self.hass, sensors) is False

    async def _async_restore_zone(
        self, zone: ZoneRuntime, prev: str, now_local: datetime
    ) -> None:
        """Out of control: undo our own windows "off" and write the safe band once.

        For a zone we stop controlling with it still off for the windows (the
        home disabled, or unloading). A shadow zone gets back only its mode;
        a zone paused for a manual change is left as the user set it.
        """
        if zone.is_paused(now_local):
            return
        try:
            await zone.climate.resume_after_windows(prev)
            if not zone.shadow:
                await zone.async_write_safe(now_local)
        except Exception:  # noqa: BLE001 - one zone never stops the others
            _LOGGER.exception("Zone %s: could not resume after the windows", zone.name)

    def _restoring(self) -> bool:
        """True while disabled with no hands-off entity on.

        Out of control that way, a zone the windows turned off gets its mode
        and the safe band back when its windows close. Hands-off writes
        nothing: the stored modes wait until control returns.
        """
        return not self.enabled and not any_on(self.hass, self.home_cfg.get(CONF_HANDS_OFF) or [])

    # --- commands ---

    async def async_set_enabled(self, enabled: bool) -> None:
        """Turn control on or off; turning it off leaves the safe band."""
        if enabled == self.enabled:
            return
        if not enabled:
            self._control_lost = True
            async with self._lock:
                if self.control:
                    await self._async_release(dt_util.now())
                self.enabled = False
        else:
            self.enabled = True
        await self._async_save()
        await self.async_request_refresh()

    async def async_window_user_action(
        self, action: Literal["OPENED", "CLOSED", "NOT_NOW"]
    ) -> None:
        """A window notification button (OPENED, CLOSED or NOT_NOW).

        Ignored while unloading: the safe band has been (or is being) left,
        and nothing would resume a pause made now. The windows switch and the
        zone statuses show the change at once; the window state changed
        outside the cycle, so they would otherwise wait for the next refresh.
        No cycle is requested: one could hold back, through the refresh
        cooldown, the cycle a window sensor or a regain asks for.
        """
        if self._unloading:
            _LOGGER.debug("Ignoring the window action %s while unloading", action)
            return
        async with self._lock:
            now = dt_util.now()
            actions = self.windows.on_user(action, now, sensors_mode=self.sensors_mode)
            await self._async_dispatch(actions)
            await self._async_save()
            if actions:
                home_open = self.windows.state == STATE_OPEN
                for zone in self.zones.values():
                    zone.note_home_windows(home_open, now)
        self.async_update_listeners()

    async def async_set_windows_open(self, on: bool) -> None:
        """The windows-open switch: the same as the OPENED / CLOSED buttons.

        A no-op in sensor mode, where the window sensors decide the state.
        """
        await self.async_window_user_action("OPENED" if on else "CLOSED")

    # --- the cycle ---

    async def _async_update_data(self) -> None:
        if not self._started or self._unloading:
            return
        async with self._lock:
            await self._async_cycle()

    async def _async_cycle(self) -> None:
        now = dt_util.utcnow()
        now_local = dt_util.as_local(now)
        control = self.control
        lost, self._control_lost = self._control_lost, False
        regain = control and (lost or not self._prev_control)
        if regain:
            # The device may have been changed while we were not in control:
            # write at once rather than wait out the write interval.
            for zone in self.zones.values():
                zone.mark_urgent()
        self._prev_control = control
        for zone in self.zones.values():
            zone.climate.new_cycle()
        ended = {z.zone_id for z in self.zones.values() if z.end_pause_if_due(now)}
        for zone in self.zones.values():
            zone.update_own_hold(zone.zone_id in self.windows.prev_modes, now)
        if control:
            # Zones the windows pause has not reached yet (opened while out of
            # control, in a manual pause since ended, in shadow since turned
            # off, or whose "off" failed), and paused zones whose manual pause
            # has since ended: pause them now, before the zones cycle, so the
            # "off" supersedes any write still pending. While the house is
            # open that is every zone; otherwise only the zones whose own
            # window sensor is on. On regaining control, zones that already
            # have a stored mode are turned off again too: the HVAC may have
            # been turned on by hand while out of control. They keep their
            # stored mode, and a zone already off gets no call.
            house = self.windows.state == STATE_OPEN and self._still_open()
            again = set(ended)
            if regain:
                again |= set(self.windows.prev_modes)
            await self._async_pause_zones(missing_only=True, again=again, own_only=not house)
        try:
            home = await self._async_home_inputs(now, now_local, control)
        except Exception as err:  # noqa: BLE001 - every zone falls back to its safe band
            _LOGGER.exception("Could not read the home inputs")
            try:
                home_open = self._home_open()
            except Exception:  # noqa: BLE001 - unknown counts as open: hold, no write
                _LOGGER.exception("Could not read the window state")
                home_open = True
            for zone in self.zones.values():
                await zone.async_home_failure(control, now_local, home_open, error_text(err))
            await self._async_monitor_zones(now, control)
            await self._async_save()
            return
        for zone in self.zones.values():
            await zone.async_cycle(home)
        await self._async_monitor_zones(now, control)
        try:
            await self._async_windows(now_local)
        except Exception:  # noqa: BLE001 - window advice never breaks control
            _LOGGER.exception("The window advice failed")
        try:
            await self._async_resume_left_zones(now_local)
        except Exception:  # noqa: BLE001 - independent of the window advice
            _LOGGER.exception("Could not resume the zones left paused by their windows")
        await self._async_save()

    async def _async_home_inputs(
        self, now: datetime, now_local: datetime, control: bool
    ) -> HomeInputs:
        start = step_floor(now_local)
        times = [dt_util.as_utc(start) + k * STEP for k in range(HORIZON_STEPS)]
        outdoor = outdoor_now(self.hass, self.home_cfg, self.ha_unit)
        items, weather_unit = await self._forecast.async_get(
            self.hass, self.home_cfg.get(CONF_WEATHER), now
        )
        points, self.forecast_fallback = cover_now(
            forecast_points(items, weather_unit, self.ha_unit), now, outdoor
        )
        self.forecast = points
        t_out = temps_at(points, times) if points else []
        dew_out = dews_at(points, times) if points else []
        t_out_now = outdoor.temp
        if t_out_now is None and points:
            t_out_now = temps_at(points, [now])[0]
        points = price_points(self.hass, self.home_cfg, now_local)
        self._cost_points = with_earlier(self._cost_points, points)
        self._price_points = points
        self.prices, self.price_fallback = step_prices(self._price_points, start, HORIZON_STEPS)
        self._update_price_issue(bool(self._price_points))
        return HomeInputs(
            now=now,
            now_local=now_local,
            start=start,
            t_out=t_out,
            dew_out=dew_out,
            t_out_now=t_out_now,
            prices=self.prices,
            control=control,
            home_open=self._home_open(),
            price_at=self._price_at,
            add_cost=self._add_cost,
        )

    def _still_open(self) -> bool:
        """In sensor mode, False once the home window sensors positively read all closed.

        The window machine follows the sensors only at the end of the cycle:
        this keeps the cycle that first sees them closed from writing "off"
        just before the resume. Sensors that are all unavailable or unknown
        count as still open.
        """
        sensors = self._home_window_sensors()
        return not sensors or any_open(self.hass, sensors) is not False

    def _home_open(self) -> bool:
        """True while the window machine says open or a home window sensor is on."""
        return self.windows.state == STATE_OPEN or any_on(
            self.hass, self.home_cfg.get(CONF_HOME_WINDOW_SENSORS) or []
        )

    def _price_at(self, when: datetime) -> float:
        """The price in force at `when` (a sampled step's start), for its cost."""
        if not self._cost_points:
            return 0.0
        return price_series(self._cost_points, dt_util.as_local(when), 1)[0][0]

    def _add_cost(
        self, when: datetime, kwh: float, price: float, zone_id: str, dehum_kwh: float
    ) -> None:
        """Add the cost of a zone's step that began at `when`, if it began today.

        `kwh` is the HVAC energy, `dehum_kwh` the dehumidifier's.
        """
        if dt_util.as_local(when).date() == dt_util.now().date():
            self.monitor.add_cost(kwh, price, zone_id, dehum_kwh)

    def _update_price_issue(self, available: bool) -> None:
        """Raise the price issue while no price can be read; remove it after.

        Removed on every cycle with prices, so one left over from before a
        restart goes too.
        """
        if available:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_PRICE_SOURCE)
            self._price_issue = False
        elif not available and not self._price_issue:
            _LOGGER.warning("No electricity prices can be read; planning for comfort only")
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                ISSUE_PRICE_SOURCE,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_PRICE_SOURCE,
            )
            self._price_issue = True

    # --- windows ---

    async def _async_windows(self, now_local: datetime) -> None:
        """Advance the window machine and act on what it returns."""
        snapshots = [s for z in self.zones.values() if (s := z.snapshot()) is not None]
        cfg = self.home_cfg
        self.favorable, self.favorable_reason = open_favorable(
            now_local,
            self.forecast,
            snapshots,
            self.settings,
            self.unit,
            aqi_good(self.hass, cfg.get(CONF_AQI_SENSOR)),
            anyone_home(self.hass, cfg.get(CONF_PEOPLE) or []),
        )
        self.close_reason = close_reason(
            now_local, self.forecast, snapshots, self.settings, self.unit
        )
        sensors = self._home_window_sensors()
        actions = self.windows.tick(
            now_local,
            self.favorable,
            self.close_reason,
            bool(sensors),
            any_open(self.hass, sensors) if sensors else None,
        )
        await self._async_dispatch(actions)

    async def _async_dispatch(self, actions: Iterable[Action]) -> None:
        """Pause or resume the zones, and send the notices.

        No notice while disabled (the machine's state still follows);
        hands-off sends them, since it only keeps us off the thermostats.
        """
        for action in actions:
            if action == PAUSE_HVAC:
                await self._async_pause_zones()
            elif action == RESUME_HVAC:
                await self._async_resume_zones()
            elif not self.enabled:
                _LOGGER.debug("Disabled: not sending the window notice %s", action[0])
            else:
                reason = self.favorable_reason if action[0] == "notify_open" else self.close_reason
                try:
                    await self.notifier.async_window_action(action, reason)
                except Exception:  # noqa: BLE001 - a failed notice never breaks control
                    _LOGGER.exception("Could not send the window notice")

    async def _async_pause_zones(
        self, *, missing_only: bool = False, again: Iterable[str] = (), own_only: bool = False
    ) -> None:
        """Turn every controlled zone's HVAC off, remembering its mode.

        A zone paused for a manual change is left as the user set it. With
        `missing_only`, zones that already have a stored mode are skipped,
        except those in `again` (a manual pause has ended): they are turned
        off again and keep their stored mode. With `own_only`, only zones
        whose own window sensor is on are paused. A mode is stored only once
        the "off" took (see `pause_for_windows`), so a failed one is tried
        again.
        """
        if not self.control:
            return
        now_local = dt_util.now()
        modes = self.windows.prev_modes
        for zone in self.zones.values():
            if zone.shadow or zone.is_paused(now_local):
                continue
            if own_only and not zone.own_windows_open():
                continue
            stored = missing_only and zone.zone_id in modes
            if stored and zone.zone_id not in again:
                continue
            try:
                prev = await zone.climate.pause_for_windows()
            except Exception:  # noqa: BLE001 - one zone never stops the others
                _LOGGER.exception("Zone %s: could not pause for the open windows", zone.name)
                continue
            if prev is not None and not stored:
                modes[zone.zone_id] = prev

    async def _async_resume_zones(self) -> None:
        """Set every controlled zone's mode back, then its plan's (or safe) band.

        A zone whose own window sensor is still on stays paused and keeps its
        stored mode; `_async_resume_left_zones` resumes it once that sensor
        closes. A zone paused for a manual change is left as the user set it.

        Out of control: disabled (no hands-off on), each stored mode is set
        back with the safe band once (`_async_restore_zone`), and nothing is
        written after; hands-off, nothing is written and the stored modes are
        kept until control returns (the regain cycle then resumes them).
        """
        now_local = dt_util.now()
        control = self.control
        restoring = not control and self._restoring()
        modes = self.windows.prev_modes
        for zone in self.zones.values():
            if zone.own_windows_open():
                continue
            if not control:
                if restoring and zone.zone_id in modes:
                    await self._async_restore_zone(zone, modes.pop(zone.zone_id), now_local)
                continue
            prev = modes.pop(zone.zone_id, None)
            await self._async_resume_zone(zone, prev, now_local)

    async def _async_resume_left_zones(self, now_local: datetime) -> None:
        """The house is closed: resume the zones paused by their own sensors.

        That is once all of a zone's own window sensors are off (a zone whose
        sensors closed while the house was open resumes here too).

        A zone that already made a climate call in this cycle has its stored
        mode dropped instead (its own write set the mode; resuming would write
        it again, possibly flipping the mode). Out of control, as in
        `_async_resume_zones`: restored while disabled, kept while hands-off.
        """
        if self.windows.state == STATE_OPEN:
            return
        control = self.control
        restoring = not control and self._restoring()
        modes = self.windows.prev_modes
        for zone_id in list(modes):
            zone = self.zones.get(zone_id)
            if zone is None:
                modes.pop(zone_id)  # a removed zone
            elif zone.own_windows_open():
                continue
            elif not control:
                if restoring:
                    await self._async_restore_zone(zone, modes.pop(zone_id), now_local)
            elif zone.acted:
                modes.pop(zone_id)
            else:
                await self._async_resume_zone(zone, modes.pop(zone_id), now_local)

    async def _async_resume_zone(
        self, zone: ZoneRuntime, prev: str | None, now_local: datetime
    ) -> None:
        """Resume one zone after the windows.

        A shadow zone gets back its stored mode (undoing our own "off") but
        no band; a zone paused for a manual change is left as the user set it.
        """
        if not self.control or zone.is_paused(now_local):
            return
        if zone.shadow:
            if prev is not None:
                try:
                    await zone.climate.resume_after_windows(prev)
                except Exception:  # noqa: BLE001 - one zone never stops the others
                    _LOGGER.exception("Zone %s: could not resume after the windows", zone.name)
            return
        if prev is None:
            prev = zone.plan.hvac_mode if zone.plan is not None else MODE_HEAT_COOL
        try:
            await zone.climate.resume_after_windows(prev)
            await zone.async_after_windows(now_local)
        except Exception:  # noqa: BLE001 - one zone never stops the others
            _LOGGER.exception("Zone %s: could not resume after the windows", zone.name)

    # --- daily refit ---

    async def _async_refit(self, now: datetime) -> None:
        """Refit every zone's models (03:30 local)."""
        for zone in self.zones.values():
            try:
                await zone.async_fit(dt_util.as_utc(now))
            except Exception:  # noqa: BLE001 - one zone never stops the others
                _LOGGER.exception("Zone %s: the daily refit failed", zone.name)

    # --- persistence ---

    def _home_dict(self) -> dict[str, Any]:
        return {
            "zone_ids": list(self.zones),
            "enabled": self.enabled,
            "windows": self.windows.to_dict(),
            "monitor": self.monitor.to_dict(),
        }

    async def _async_save(self, *, force: bool = False) -> None:
        """Save the home state if it changed (or always, with `force`).

        A change that must survive a crash (the zone ids, enabled, the window
        machine with its stored modes) is saved at once, and so is everything
        with `force` (setup and unload: that also writes a pending delayed
        save). The monitor and cost churn alone waits HOME_SAVE_DELAY.
        """
        data = self._home_dict()
        if not force and data == self._saved:
            return
        if force or self._saved is None or _durable(data) != _durable(self._saved):
            await self._store.async_save(data)
        else:
            self._store.async_delay_save(data)
        self._saved = data


def _durable(data: dict[str, Any]) -> dict[str, Any]:
    """The home state without the monitor (its churn may wait for a delayed save)."""
    return {key: value for key, value in data.items() if key != "monitor"}

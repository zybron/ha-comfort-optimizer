"""One zone at runtime: its readings, models, plan, status and device writes.

`HomeCoordinator` runs `ZoneRuntime.async_cycle` once per cycle with the
home-level inputs (`HomeInputs`). The cycle, in order:

1. Append the completed 15-minute samples to the store.
2. Read the indoor temperature and humidity (keeping the last numeric values)
   and the occupancy.
3. Not in control (disabled or hands-off): status hands_off, no writes.
4. Stale (no indoor temperature or no climate for stale_min) or no outdoor
   temperature: write the safe band once, status stale_data. Before the
   first reading: status learning, no writes. These holds still verify the
   last write (step 6).
5. A manual change pauses the zone until pause_until (status paused_manual).
   A thermostat turned off by hand holds the zone until someone turns it on
   by hand or presses Resume (`held_off`), with no time limit.
6. Verify the last write once it is 5 minutes old (False: comfort at risk;
   not in shadow or while paused).
7. The per-step limits (set back while unoccupied), the plan (always applied when there is one;
   infeasible only sets `comfort_at_risk`), the humidity adjustments.
8. Open windows: no climate writes, the dehumidifier off.
9. Write the plan (urgent when occupancy returns or a pause ends; outside
   the limits or with comfort at risk it skips the write interval, but not
   the minimum change), then the fan and dehumidifier, then
   `ensure_fan_not_always_on` (after the write, since a successful fan-mode
   call clears a failed write's flag).

Shadow mode makes no device calls; the would-be climate write goes to the
logbook once per change. Any exception sets status error, writes the safe
band (guarded) and leaves the other zones alone. The safe band is never
written while the house or the zone's windows are open or the zone is paused
for a manual change (the status is reported all the same).
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Callable, Coroutine, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from functools import partial
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from homeassistant.components.logbook import async_log_entry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.util import dt as dt_util

from .actuator import MODE_OFF, ClimateActuator, ClimateCaps, DehumidifierActuator, FanActuator
from .const import (
    CONF_BEDROOM,
    CONF_CLIMATE,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_FAN_CONTROL,
    CONF_MANUAL_PAUSE_H,
    CONF_OCCUPANCY_SENSORS,
    CONF_OVERRIDES,
    CONF_RECOVERY_MIN,
    CONF_STALE_MIN,
    CONF_UNOCC_DELAY_MIN,
    CONF_WINDOW_SENSORS,
    DEFAULT_MANUAL_PAUSE_H,
    DEFAULT_RECOVERY_MIN,
    DEFAULT_STALE_MIN,
    DEFAULT_UNOCC_DELAY_MIN,
    DOMAIN,
    TITLE,
)
from .baseline import async_derive_baselines, window_before
from .core.baseline import (
    BaselineSchedule,
    DehumSchedule,
    baseline_dehum_step,
    baseline_step,
)
from .core.clock import parse_utc
from .core.comfort import limits_at
from .core.humidity import (
    dehumidifier_should_run,
    fit_humidity,
    hvac_dehumidify_adjust,
    predict_rh,
)
from .core.model import fit_thermal, next_mass, stored_heat
from .core.occupancy import OccupancyTracker, setback_limits
from .core.planner import plan_zone, safe_band
from .core.types import (
    ComfortLimits,
    ComfortSettings,
    HumidityParams,
    Plan,
    PlanInput,
    Sample,
    ThermalParams,
    ZoneSnapshot,
)
from .core.validation import finite_float, fmt_value
from .history import LiveSampler, async_seed_samples
from .inputs import (
    HORIZON_STEPS,
    STEP,
    any_on,
    any_open,
    known_state,
    step_floor,
    zone_humidity,
    zone_temperature,
)
from .settings import zone_settings
from .store import SAMPLE_RETENTION, ZoneStore
from .textutil import ascii_text

if TYPE_CHECKING:
    from .monitor import ComfortMonitor

_LOGGER = logging.getLogger(__name__)

# Climate states that say nothing about the mode.
_NO_MODE_STATES = ("unavailable", "unknown")

# Seed from the recorder while a zone has less than 2 days of samples.
SEED_BELOW = int(timedelta(days=2) / STEP)
# The longest stretch of missed steps sampled at once.
MAX_SAMPLE_GAP = timedelta(days=1)
# Plan steps that get the setback limits while unoccupied: the current step
# and the state at its end (the planner judges a step's end against the next
# step's limits too, so a setback on step 0 alone would never widen the band).
# Later steps assume the zone is occupied again.
SETBACK_STEPS = 2
# Steps of the plan that make its regime (cool / heat / idle) now.
REGIME_STEPS = 4
# A write is verified on the first cycle at least this long after it, so a
# refresh seconds after a write (a sensor change) does not judge a thermostat
# that has not reported back yet.
VERIFY_AFTER = timedelta(minutes=5)
# Steps of the plan the dehumidifier compares the price now against (6 h).
CHEAP_STEPS = 24
# Without rated watts, a running dehumidifier step is this percentile of the
# recent sampled steps in which it ran.
DEHUM_STEP_PERCENTILE = 90
# After a climate swap the model stays low-confidence for the planner until
# this many samples (7 days) have been collected since the swap.
SWAP_TRUST_SAMPLES = 672
# Plans kept for diagnostics (memory only, not persisted).
PLAN_HISTORY = 8
# A zone paused by its own window sensors stays held this long while they all
# read unknown or unavailable (a sensor not reporting yet after a restart).
WINDOW_UNKNOWN_HOLD = timedelta(minutes=30)
REASON_SAFE = "safe band"
REASON_CLIMATE_CHANGED = "climate entity changed"
ERROR_NO_OUTDOOR = "no outdoor temperature"
ERROR_NO_READING = "waiting for first reading"


type Regime = Literal["cool", "heat", "idle"]


class ZoneStatus(StrEnum):
    """The zone status sensor's state."""

    ACTIVE = "active"
    SHADOW = "shadow"
    LEARNING = "learning"
    PAUSED_MANUAL = "paused_manual"
    HANDS_OFF = "hands_off"
    WINDOWS_OPEN = "windows_open"
    STALE_DATA = "stale_data"
    ERROR = "error"


# Highest priority first.
STATUS_PRIORITY = (
    ZoneStatus.HANDS_OFF,
    ZoneStatus.ERROR,
    ZoneStatus.STALE_DATA,
    ZoneStatus.WINDOWS_OPEN,
    ZoneStatus.PAUSED_MANUAL,
    ZoneStatus.LEARNING,
    ZoneStatus.SHADOW,
    ZoneStatus.ACTIVE,
)


def pick_status(flags: Iterable[ZoneStatus]) -> ZoneStatus:
    """The highest-priority status in `flags` (active when there are none)."""
    present = set(flags)
    return next((s for s in STATUS_PRIORITY if s in present), ZoneStatus.ACTIVE)


def error_text(err: BaseException) -> str:
    """A short plain-ASCII description of an exception."""
    message = str(err)
    name = type(err).__name__
    return ascii_text(f"{name}: {message}" if message else name)


def _load_schedule[S: (BaselineSchedule, DehumSchedule)](
    kind: type[S], raw: Any, zone_name: str
) -> S | None:
    """A stored baseline schedule; None if there is none or it is malformed."""
    if raw is None:
        return None
    try:
        return kind.from_dict(raw)
    except ValueError as err:
        _LOGGER.warning("Zone %s: ignoring the stored baseline: %s", zone_name, err)
        return None


@dataclass(frozen=True, slots=True)
class HomeInputs:
    """The home-level inputs of one cycle, in the home unit.

    `start` is the plan's step 0 (local); `t_out` and `prices` have one value
    per step, and `dew_out` the forecast outdoor dew point per step (None where
    the forecast has none; empty without a forecast). `control` is False
    while the home is disabled or hands-off.
    `home_open` is True while the window machine says the house is open or a
    home window sensor is on. `t_out_now` is None without any outdoor
    temperature. `price_at` gives the price in force at a time; `add_cost`
    takes a zone's step start, its HVAC kWh, its price, the zone id and its
    dehumidifier kWh.
    """

    now: datetime
    now_local: datetime
    start: datetime
    t_out: list[float]
    dew_out: list[float | None]
    t_out_now: float | None
    prices: list[float]
    control: bool
    home_open: bool
    price_at: Callable[[datetime], float]
    add_cost: Callable[[datetime, float, float, str, float], None]


class ZoneRuntime:
    """One zone: what entities read, and the per-zone cycle.

    Attributes read by entities: `status`, `plan`, `band`, `rh_pred`, `params`, `hparams`,
    `occupied`, `pause_until`, `shadow`, `t_in`, `rh_in`, `limits_now`,
    `last_error`, `comfort_at_risk`, `minutes_outside_today`, `seeding`,
    `model_low_conf_reason`, `plan_history` (diagnostics), `baseline`,
    `dehum_baseline`, `left_shadow_at` (Est. saved).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        zone_id: str,
        zone_cfg: Mapping[str, Any],
        home_cfg: Mapping[str, Any],
        home: ComfortSettings,
        unit: str,
        request_refresh: Callable[[], Coroutine[Any, Any, None]],
        create_task: Callable[[Coroutine[Any, Any, None], str], object],
        manual_allowed: Callable[[], bool],
        monitor: ComfortMonitor,
        shadow_release: Callable[[ZoneRuntime], Coroutine[Any, Any, None]],
    ) -> None:
        self._hass = hass
        self.zone_id = zone_id
        self.cfg = zone_cfg
        self.name = str(zone_cfg.get("name") or zone_id)
        self._home_cfg = home_cfg
        self._ha_unit = home_cfg["unit"]
        self.unit = unit
        self.settings = zone_settings(home, zone_cfg.get(CONF_OVERRIDES) or {})
        self._request_refresh = request_refresh
        self._create_task = create_task
        self._manual_allowed = manual_allowed
        self._monitor = monitor
        self._shadow_release = shadow_release
        self.climate_id: str = zone_cfg[CONF_CLIMATE]
        self.climate = ClimateActuator(
            hass, zone_cfg, home_cfg["unit"], zone_id=zone_id, zone_name=self.name
        )
        fan = zone_cfg.get(CONF_FAN_CONTROL)
        dehum = zone_cfg.get(CONF_DEHUMIDIFIER)
        self.fan = FanActuator(hass, fan) if fan else None
        self.dehumidifier = DehumidifierActuator(hass, dehum) if dehum else None
        self.window_sensors: list[str] = list(zone_cfg.get(CONF_WINDOW_SENSORS) or [])
        self.occupancy_sensors: list[str] = list(zone_cfg.get(CONF_OCCUPANCY_SENSORS) or [])
        self.sampler = LiveSampler(hass, home_cfg, zone_cfg)
        self._store = ZoneStore(hass, entry_id, zone_id)
        self._occupancy = self._new_tracker(None)

        self.status = ZoneStatus.LEARNING
        self.plan: Plan | None = None
        # The predicted indoor RH (%) at each plan step (None: no prediction).
        self.rh_pred: list[float | None] = []
        self.params: ThermalParams | None = None
        self.hparams: HumidityParams | None = None
        self.samples: list[Sample] = []
        self.occupied = True
        self.pause_until: datetime | None = None
        # The thermostat was turned off by hand: the zone stays out of it
        # (status paused_manual) until it is turned on by hand or Resume.
        self.held_off = False
        self.shadow = True
        self.t_in: float | None = None
        self.rh_in: float | None = None
        self.limits_now: ComfortLimits = limits_at(self.settings, dt_util.now())
        self.last_error: str | None = None
        self.comfort_at_risk = False
        self.seeding = False
        self.model_low_conf_reason: str | None = None
        self.model_climate: str | None = None
        # When the climate entity was swapped (UTC), until SWAP_TRUST_SAMPLES
        # samples have been collected since; persisted.
        self.climate_swapped_at: datetime | None = None
        # What the zone's own thermostat and dehumidifier used to do, learned
        # from the recorder when the zone first left shadow mode (Est. saved);
        # persisted. `left_shadow_at` (UTC) is the last time shadow turned off.
        self.baseline: BaselineSchedule | None = None
        self.dehum_baseline: DehumSchedule | None = None
        self.left_shadow_at: datetime | None = None
        # One baseline learn at a time; the background first-shadow-off learn.
        self._baseline_lock = asyncio.Lock()
        self._baseline_task: asyncio.Task[None] | None = None
        # The baseline's simulated indoor temperature and RH, reset to the
        # real ones at local midnight (and set from them on first use after a
        # restart); memory only.
        self.baseline_t: float | None = None
        self.baseline_m: float | None = None
        self.baseline_rh: float | None = None
        self._baseline_day: date | None = None
        # The last PLAN_HISTORY plans, oldest first (memory only): t (UTC
        # ISO), mode, low, high, reason, feasible.
        self.plan_history: deque[dict[str, Any]] = deque(maxlen=PLAN_HISTORY)

        started = dt_util.utcnow()
        self._t_in_at = started
        self._rh_in_at = started
        self._climate_at = started
        self._caps: ClimateCaps | None = None
        self._safe_written = False
        self._urgent = False
        # Control was just regained: set only by mark_urgent, cleared at the
        # end of the cycle that consumed it. Manual changes are not judged
        # meanwhile (the device may still show what was set while we were out).
        self._regain = False
        # A climate call (plan or safe band) was made in the current cycle.
        self._acted = False
        self._cycled = False
        self._state_dirty = False
        self._plan_high: float | None = None
        self._low_fan = False
        self._run_dehum = False
        self._in_control = False
        self._shadow_logged: tuple[str, float, float] | None = None
        # A manual pause ended (in time or by the resume button) since the
        # last end_pause_if_due().
        self._pause_ended = False
        self._sampled_until: datetime | None = None
        # Held by its own window sensors while they are all unknown or
        # unavailable (only with a stored windows mode), since this time.
        # Runtime only: after a restart the clock starts at the first cycle.
        self._own_unknown_since: datetime | None = None
        self._own_hold = False

    # --- setup and persistence ---

    def apply_settings(self, home: ComfortSettings, cfg: Mapping[str, Any]) -> None:
        """Take new comfort settings (the home's, and this zone's overrides in `cfg`)."""
        self.cfg = cfg
        self.settings = zone_settings(home, cfg.get(CONF_OVERRIDES) or {})
        self.limits_now = limits_at(self.settings, dt_util.now())

    def _new_tracker(self, data: Any) -> OccupancyTracker:
        minutes = self.cfg.get(CONF_UNOCC_DELAY_MIN)
        delay = timedelta(minutes=DEFAULT_UNOCC_DELAY_MIN if minutes is None else minutes)
        return OccupancyTracker.from_dict(
            data,
            delay=max(delay, timedelta(seconds=1)),
            bedroom=bool(self.cfg.get(CONF_BEDROOM)),
            has_sensors=bool(self.occupancy_sensors),
        )

    async def async_load(self) -> None:
        """Load the stored samples, models and runtime state."""
        samples, self.params, self.hparams, state = await self._store.async_load()
        self.samples = sorted(samples, key=lambda s: s.t)
        if self.samples:
            self._sampled_until = self.samples[-1].t + STEP
        self.pause_until = parse_utc(state.get("pause_until"))
        held_off = state.get("held_off")
        self.held_off = held_off if isinstance(held_off, bool) else False
        shadow = state.get("shadow")
        self.shadow = shadow if isinstance(shadow, bool) else True
        self._occupancy = self._new_tracker(state.get("occupancy"))
        self.occupied = self._occupancy.occupied
        reason = state.get("model_low_conf_reason")
        self.model_low_conf_reason = reason if isinstance(reason, str) else None
        climate = state.get("model_climate")
        self.model_climate = climate if isinstance(climate, str) else None
        self.climate_swapped_at = parse_utc(state.get("climate_swapped_at"))
        self.left_shadow_at = parse_utc(state.get("left_shadow_at"))
        self.baseline = _load_schedule(BaselineSchedule, state.get("baseline"), self.name)
        self.dehum_baseline = _load_schedule(DehumSchedule, state.get("dehum_baseline"), self.name)
        await self._async_check_climate_swap()

    async def _async_check_climate_swap(self) -> None:
        """A model fitted on another climate entity is kept but low-confidence.

        The swap time is kept too: the planner treats the model as
        low-confidence until SWAP_TRUST_SAMPLES samples have been collected
        since (see `_plan_params`), even once a refit has ended `learning`.
        """
        if self.model_climate is not None and self.model_climate != self.climate_id:
            if self.params is not None:
                _LOGGER.info(
                    "Zone %s: the climate entity changed from %s to %s; the learned model "
                    "is kept as low-confidence until it is refitted",
                    self.name,
                    self.model_climate,
                    self.climate_id,
                )
                self.params = replace(self.params, low_confidence=True)
                self.model_low_conf_reason = REASON_CLIMATE_CHANGED
                await self._store.async_save_models(self.params, self.hparams)
            self.model_climate = self.climate_id
            self.climate_swapped_at = dt_util.utcnow()
            await self.async_save_state()
        elif self.model_climate is None:
            self.model_climate = self.climate_id
            await self.async_save_state()

    @property
    def _swap_cautious(self) -> bool:
        """True until SWAP_TRUST_SAMPLES samples exist since a climate swap."""
        since = self.climate_swapped_at
        if since is None:
            return False
        return sum(1 for s in self.samples if s.t >= since) < SWAP_TRUST_SAMPLES

    @property
    def _plan_params(self) -> ThermalParams | None:
        """The model as the planner and the setback use it: low-confidence
        (the full margin, the setback cap) while a climate swap is recent."""
        params = self.params
        if params is None or params.low_confidence or not self._swap_cautious:
            return params
        return replace(params, low_confidence=True)

    def _check_swap_trusted(self) -> None:
        """Forget the swap time once enough samples have been collected since."""
        if self.climate_swapped_at is not None and not self._swap_cautious:
            self.climate_swapped_at = None
            self._state_dirty = True

    def state_dict(self) -> dict[str, Any]:
        """The runtime state that survives a restart (JSON-safe)."""
        return {
            "pause_until": None if self.pause_until is None else self.pause_until.isoformat(),
            "held_off": self.held_off,
            "shadow": self.shadow,
            "occupancy": self._occupancy.to_dict(),
            "model_low_conf_reason": self.model_low_conf_reason,
            "model_climate": self.model_climate,
            "climate_swapped_at": (
                None if self.climate_swapped_at is None else self.climate_swapped_at.isoformat()
            ),
            "left_shadow_at": (
                None if self.left_shadow_at is None else self.left_shadow_at.isoformat()
            ),
            "baseline": None if self.baseline is None else self.baseline.to_dict(),
            "dehum_baseline": (
                None if self.dehum_baseline is None else self.dehum_baseline.to_dict()
            ),
        }

    async def async_save_state(self) -> None:
        """Save the runtime state now."""
        await self._store.async_save_state(self.state_dict())

    async def async_flush(self) -> None:
        """Write a pending samples save now (at unload)."""
        await self._store.async_flush()

    def release_store(self) -> None:
        """Drop the zone's Store objects from the live registry (at unload)."""
        self._store.release()

    @property
    def needs_seed(self) -> bool:
        """True while the zone has less than 2 days of samples."""
        return len(self.samples) < SEED_BELOW

    async def async_seed(self) -> None:
        """Seed the samples from the recorder, then fit the models.

        An empty result changes nothing (seeding is tried again at the next
        setup). Never raises.
        """
        self.seeding = True
        try:
            seeded = await async_seed_samples(self._hass, self._home_cfg, self.cfg)
            if not seeded:
                return
            self._merge_samples(seeded)
            await self._store.async_save_samples(self.samples)
            await self.async_fit(dt_util.utcnow())
        except Exception:  # noqa: BLE001 - seeding is best-effort
            _LOGGER.exception("Zone %s: seeding from history failed", self.name)
        finally:
            self.seeding = False

    def _merge_samples(self, older: Iterable[Sample]) -> None:
        """Add `older` samples; a sample already held for the same step wins."""
        by_time = {s.t: s for s in older}
        by_time.update({s.t: s for s in self.samples})
        self.samples = [by_time[t] for t in sorted(by_time)]
        if self.samples:
            end = self.samples[-1].t + STEP
            if self._sampled_until is None or end > self._sampled_until:
                self._sampled_until = end

    async def async_fit(self, now: datetime) -> None:
        """Refit both models in the executor and save them.

        A fit with too little data keeps the current model.
        """
        samples = list(self.samples)
        thermal = await self._hass.async_add_executor_job(
            partial(fit_thermal, samples, now, unit=self.unit)
        )
        humidity = await self._hass.async_add_executor_job(
            partial(fit_humidity, samples, now, unit=self.unit)
        )
        if thermal is not None:
            self.params = thermal
            self.model_low_conf_reason = None
            self.model_climate = self.climate_id
        if humidity is not None:
            self.hparams = humidity
        await self._store.async_save_models(self.params, self.hparams)
        await self.async_save_state()

    # --- commands (buttons and switches) ---

    async def async_resume(self) -> None:
        """End a manual-change pause, or a hand-set off, now."""
        if self.pause_until is not None or self.held_off:
            self._pause_ended = True
        self.pause_until = None
        self.held_off = False
        self._urgent = True
        await self.async_save_state()
        await self._request_refresh()

    async def async_reset_learning(self) -> None:
        """Forget the samples and the learned models."""
        self.params = None
        self.hparams = None
        self.samples = []
        self.model_low_conf_reason = None
        self.model_climate = self.climate_id
        self.climate_swapped_at = None
        await self._store.async_save_samples(self.samples)
        await self._store.async_save_models(None, None)
        await self.async_save_state()
        await self._request_refresh()

    async def async_set_shadow(self, shadow: bool) -> None:
        """Turn shadow mode on or off.

        Turning it on hands the device back: the home's `shadow_release`
        leaves the safe band once (as disabling does), not over open windows,
        a windows pause, a manual pause or while out of control.

        Turning it off is a regain of control: the device may have been
        changed while in shadow, so the next write is urgent, manual changes
        are not judged until that cycle, and a cycle that does not act adopts
        the device's settings.

        Every turn-off stores `left_shadow_at`; the first one for a zone with
        no baseline also learns the baseline from the 28 days before now, in
        the background after the switch (the recorder read must not delay the
        regain of control).
        """
        if not self.shadow and shadow:
            await self._shadow_release(self)
        leaving = self.shadow and not shadow
        if leaving:
            self.mark_urgent()
            self.left_shadow_at = dt_util.utcnow()
        self.shadow = shadow
        self._shadow_logged = None
        await self.async_save_state()
        if leaving and self.baseline is None and self.left_shadow_at is not None:
            self._start_baseline_task(self.left_shadow_at)
        await self._request_refresh()

    def _start_baseline_task(self, end: datetime) -> None:
        """Learn the baseline from the 28 days before `end` in the background."""
        if self._baseline_task is not None and not self._baseline_task.done():
            return
        self._baseline_task = self._hass.async_create_background_task(
            self._async_first_baseline(end), f"comfort_optimizer baseline {self.zone_id}"
        )

    async def _async_first_baseline(self, end: datetime) -> None:
        """The background learn of a zone's first baseline; never raises."""
        try:
            if await self._async_learn_baseline(end, only_if_missing=True):
                await self.async_save_state()
                await self._request_refresh()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the baseline never breaks the zone
            _LOGGER.warning("Zone %s: could not learn the baseline", self.name, exc_info=True)

    async def async_cancel_baseline(self) -> None:
        """Stop a running background learn (at unload)."""
        task, self._baseline_task = self._baseline_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.wait({task})

    async def async_relearn_baseline(self) -> None:
        """Learn the baseline again, from the 28 days before shadow mode was left.

        Before now instead while the zone is in shadow or has never left it.
        A history that cannot be read keeps the baseline there is.
        """
        end = dt_util.utcnow()
        if not self.shadow and self.left_shadow_at is not None:
            end = self.left_shadow_at
        if await self._async_learn_baseline(end):
            await self.async_save_state()
            await self._request_refresh()

    async def _async_learn_baseline(self, end: datetime, *, only_if_missing: bool = False) -> bool:
        """Derive the baseline schedules from the 28 days before `end`; True if kept.

        Never raises: a failure is logged and leaves the baseline as it was.
        With `only_if_missing` nothing is read or replaced when a baseline
        exists by the time this holds the lock (a re-learn got there first).
        """
        start, end = window_before(end)
        try:
            async with self._baseline_lock:
                if only_if_missing and self.baseline is not None:
                    return False
                derived = await async_derive_baselines(
                    self._hass, self._home_cfg, self.cfg, self.settings, start, end
                )
        except Exception as err:  # noqa: BLE001 - the baseline never breaks the zone
            _LOGGER.warning("Zone %s: could not learn the baseline: %s", self.name, err)
            return False
        if derived is None:
            return False
        self.baseline, self.dehum_baseline = derived.thermostat, derived.dehum
        return True

    # --- events ---

    @callback
    def async_on_state(self, event: Event[EventStateChangedData]) -> None:
        """A role entity changed: keep it for sampling; check the climate."""
        state = event.data["new_state"]
        if state is None:
            return
        self.sampler.record(state)
        if state.entity_id == self.climate_id:
            self.climate.observe(state)
            self._check_manual(state)

    def _check_manual(self, state: State) -> None:
        """Pause on a hand change, judged with control as it is right now.

        Not while shadow, paused, out of control (live: the home's
        `manual_allowed`, which is also False until a cycle after a control
        loss), or while a regain of control is being consumed.
        """
        if self.held_off:
            self._check_held_off_ended(state)
            return
        if self.shadow or self.pause_until is not None or self._regain:
            return
        if not self._manual_allowed():
            return
        pause = self._manual_pause()
        if pause <= timedelta(0) or not self.climate.is_manual_change(state):
            return
        if state.state == MODE_OFF:
            self.held_off = True
            self.status = pick_status({self.status, ZoneStatus.PAUSED_MANUAL})
            _LOGGER.info(
                "Zone %s: %s was turned off by hand; staying out of it until it is "
                "turned on by hand or Resume is pressed",
                self.name,
                self.climate_id,
            )
            self._create_task(
                self.async_save_state(), f"comfort_optimizer save {self.zone_id}"
            )
            return
        self.pause_until = dt_util.utcnow() + pause
        self.status = pick_status({self.status, ZoneStatus.PAUSED_MANUAL})
        _LOGGER.info(
            "Zone %s: %s was changed by hand; pausing until %s",
            self.name,
            self.climate_id,
            dt_util.as_local(self.pause_until).strftime("%H:%M"),
        )
        self._create_task(self.async_save_state(), f"comfort_optimizer save {self.zone_id}")

    def _manual_pause(self) -> timedelta:
        hours = self.cfg.get(CONF_MANUAL_PAUSE_H)
        return timedelta(hours=DEFAULT_MANUAL_PAUSE_H if hours is None else hours)

    def _check_held_off_ended(self, state: State) -> None:
        """The thermostat turned on again by hand: the usual manual pause starts.

        Anything but a reading of "off" counts, except an unavailable or
        unknown state, which says nothing about the mode. Our own writes are
        not judged here: none are made while held (Resume clears the hold
        first).
        """
        if state.state == MODE_OFF or state.state in _NO_MODE_STATES:
            return
        self.held_off = False
        pause = self._manual_pause()
        if self._manual_allowed() and pause > timedelta(0):
            self.pause_until = dt_util.utcnow() + pause
        _LOGGER.info(
            "Zone %s: %s was turned on by hand; the manual pause starts",
            self.name,
            self.climate_id,
        )
        self.status = pick_status({self.status, ZoneStatus.PAUSED_MANUAL})
        self._create_task(self.async_save_state(), f"comfort_optimizer save {self.zone_id}")

    # --- the cycle ---

    async def async_cycle(self, home: HomeInputs) -> None:
        """Run one cycle. Never raises: a failure is status error plus the safe band.

        The coordinator calls `climate.new_cycle()` first.
        """
        self._acted = False
        self.comfort_at_risk = False
        self._in_control = home.control and not self.shadow
        self.last_error = None
        try:
            flags = await self._async_cycle(home)
        except Exception as err:  # noqa: BLE001 - one zone never breaks the others
            _LOGGER.exception("Zone %s: the cycle failed", self.name)
            self.last_error = error_text(err)
            flags = self._base_flags() | {ZoneStatus.ERROR}
            await self._async_hold_safe(home.control, home.now_local, home.home_open)
        self.status = pick_status(flags)
        self._end_cycle()
        if self._state_dirty:
            self._state_dirty = False
            try:
                await self.async_save_state()
            except Exception:  # noqa: BLE001 - saved again on the next change
                _LOGGER.exception("Zone %s: could not save the runtime state", self.name)

    async def async_home_failure(
        self, control: bool, now_local: datetime, home_open: bool, message: str
    ) -> None:
        """The home inputs could not be read: status error and the safe band."""
        self._acted = False
        self.last_error = message
        self.status = pick_status(self._base_flags() | {ZoneStatus.ERROR})
        await self._async_hold_safe(control, now_local, home_open)
        self._end_cycle()

    def _end_cycle(self) -> None:
        """Mark the cycle done; consume a regain of control.

        A regain whose cycle made no climate call (any hold) adopts the
        device's current settings as the baseline for manual changes, unless
        a write is still pending (it keeps its verify and retry); `_urgent`
        stays set, so the next real write is made at once.
        """
        self._cycled = True
        if not self._regain:
            return
        self._regain = False
        if not self._acted and not self.shadow:
            self.climate.adopt_state()

    @property
    def acted(self) -> bool:
        """True if the current (or last) cycle made a climate call."""
        return self._acted

    def mark_urgent(self) -> None:
        """Make the next write urgent (control was just regained, or shadow turned off).

        Also re-arms the safe band of a zone held on it: the device may have
        been changed meanwhile (the holds of `_async_hold_safe` still apply).
        """
        self._urgent = True
        self._regain = True
        self._safe_written = False

    def end_pause_if_due(self, now: datetime) -> bool:
        """End a manual pause that has run out; True if one ended since the last call."""
        self._check_pause(now)
        ended, self._pause_ended = self._pause_ended, False
        return ended

    def is_paused(self, now: datetime) -> bool:
        """True while a manual-change pause runs, or the thermostat is held off by hand."""
        return self.held_off or (self.pause_until is not None and now < self.pause_until)

    def note_home_windows(self, home_open: bool, now: datetime) -> None:
        """Show a window button's effect on the status now; the next cycle confirms it.

        Mirrors the cycle: open windows rank below hands-off, an error and
        stale data, and a zone with no reading yet stays as it is. Closing
        drops the flag unless the zone's own windows are open, and shows a
        running manual pause again.
        """
        if home_open:
            if self.t_in is not None and self._caps is not None:
                self.status = pick_status({self.status, ZoneStatus.WINDOWS_OPEN})
            return
        if self.status is not ZoneStatus.WINDOWS_OPEN or self.own_windows_open():
            return
        flags = self._base_flags()
        if self.is_paused(now):
            flags.add(ZoneStatus.PAUSED_MANUAL)
        self.status = pick_status(flags)

    @property
    def minutes_outside_today(self) -> int:
        """Minutes outside the comfort limits today (from the home's monitor)."""
        return self._monitor.minutes(self.zone_id, "today")

    def read_now(self, now: datetime) -> None:
        """Read the temperature and humidity now (between cycles)."""
        self._read(now)

    def own_windows_open(self) -> bool:
        """True while one of the zone's own window sensors is on.

        Also True while the zone is held (`update_own_hold`) and its sensors
        all still read unknown or unavailable.
        """
        if any_on(self._hass, self.window_sensors):
            return True
        return self._own_hold and any_open(self._hass, self.window_sensors) is None

    def update_own_hold(self, stored: bool, now: datetime) -> None:
        """Hold a zone paused by its windows while its own sensors do not report.

        Called once per cycle, before anything else uses the window state.
        With a stored windows mode (`stored`) and every own window sensor
        unknown or unavailable, the zone counts as open for at most
        WINDOW_UNKNOWN_HOLD from the first cycle that saw that; then the
        sensors count as closed (one warning). A zone without a stored mode
        is never held: a new pause needs a sensor that reads on.
        """
        sensors = self.window_sensors
        if not stored or not sensors or any_open(self._hass, sensors) is not None:
            self._own_unknown_since = None
            self._own_hold = False
            return
        if self._own_unknown_since is None:
            self._own_unknown_since = now
        if now - self._own_unknown_since < WINDOW_UNKNOWN_HOLD:
            self._own_hold = True
            return
        if self._own_hold:
            _LOGGER.warning(
                "Zone %s: its window sensors have not been reporting for %d minutes; "
                "counting them as closed and resuming the zone",
                self.name,
                WINDOW_UNKNOWN_HOLD // timedelta(minutes=1),
            )
        self._own_hold = False

    @property
    def has_cycled(self) -> bool:
        """True once the zone has completed a cycle (or a home-failure cycle)."""
        return self._cycled

    def _base_flags(self) -> set[ZoneStatus]:
        flags = {ZoneStatus.ACTIVE}
        if self.shadow:
            flags.add(ZoneStatus.SHADOW)
        if self.seeding or self.params is None or self.params.low_confidence:
            flags.add(ZoneStatus.LEARNING)
        return flags

    async def _async_cycle(self, home: HomeInputs) -> set[ZoneStatus]:
        flags = self._base_flags()
        await self._async_append_samples(home)
        self._check_swap_trusted()
        climate = self._read(home.now)
        became_occupied = self._update_occupancy(home)
        self.limits_now = self._current_limits(home)
        if not home.control:
            return flags | {ZoneStatus.HANDS_OFF}
        if home.t_out_now is None:
            self.last_error = ERROR_NO_OUTDOOR
            await self._async_hold_safe(True, home.now_local, home.home_open)
            await self._async_check_write(home.now, self.is_paused(home.now))
            return flags | {ZoneStatus.STALE_DATA}
        if self._is_stale(home.now):
            await self._async_hold_safe(True, home.now_local, home.home_open)
            await self._async_check_write(home.now, self.is_paused(home.now))
            return flags | {ZoneStatus.STALE_DATA}
        if self.t_in is None or self._caps is None:
            # No reading yet; stale after stale_min.
            self.last_error = ERROR_NO_READING
            await self._async_check_write(home.now, self.is_paused(home.now))
            return flags | {ZoneStatus.LEARNING}
        paused = self._check_pause(home.now)
        await self._async_check_write(home.now, paused)
        plan = await self._async_plan(home, climate)
        self.plan = plan
        self.plan_history.append(
            {
                "t": home.now.isoformat(),
                "mode": plan.hvac_mode,
                "low": plan.low,
                "high": plan.high,
                "reason": plan.reason,
                "feasible": plan.feasible,
            }
        )
        self._safe_written = False
        if not plan.feasible:
            self.comfort_at_risk = True
        self._humidity_targets(plan, home.prices)
        windows_open = home.home_open or self.own_windows_open()
        # Open windows turn the dehumidifier off (not in shadow, which keeps
        # the plan's decision): the prediction follows what it will really do.
        dehum_on = self._run_dehum and not (windows_open and not self.shadow)
        self.rh_pred = self._predict_rh(plan, home.dew_out, dehum_on=dehum_on)
        if windows_open:
            if not self.shadow and self.dehumidifier is not None:
                await self.dehumidifier.set(False, self.limits_now.humidity_goal)
            return flags | {ZoneStatus.WINDOWS_OPEN}
        if paused:
            return flags | {ZoneStatus.PAUSED_MANUAL}
        await self._async_act(plan, urgent=became_occupied)
        return flags

    async def _async_check_write(self, now: datetime, paused: bool) -> None:
        """Verify the last write (not in shadow or a manual pause); False: comfort at risk.

        Run on the hold paths too (stale, no outdoor temperature, no reading),
        after their safe band, so a pending write is still resolved there.
        """
        if not self.shadow and not paused and not await self._async_verify(now):
            self.comfort_at_risk = True

    async def _async_verify(self, now: datetime) -> bool:
        """Verify the last write once it is VERIFY_AFTER old (True until then)."""
        written = self.climate.written_at
        if written is not None and now - written < VERIFY_AFTER:
            return True
        return await self.climate.verify()

    # --- readings ---

    def _read(self, now: datetime) -> State | None:
        """Read the climate, temperature and humidity; keep the last numeric ones."""
        climate = known_state(self._hass, self.climate_id)
        if climate is not None:
            self._climate_at = now
            self._caps = ClimateCaps.from_state(
                climate, self.cfg, self._ha_unit, self._hass.config.units.temperature_unit
            )
        t_in = zone_temperature(self._hass, self.cfg, climate, self._ha_unit)
        if t_in is not None:
            self.t_in, self._t_in_at = t_in, now
        rh_in = zone_humidity(self._hass, self.cfg, climate)
        if rh_in is not None:
            self.rh_in, self._rh_in_at = rh_in, now
        elif now - self._rh_in_at >= self._stale_after:
            self.rh_in = None
        return climate

    @property
    def _stale_after(self) -> timedelta:
        minutes = self.cfg.get(CONF_STALE_MIN)
        return timedelta(minutes=DEFAULT_STALE_MIN if minutes is None else minutes)

    def _is_stale(self, now: datetime) -> bool:
        """No indoor temperature, or no climate, for stale_min."""
        limit = self._stale_after
        return now - self._t_in_at >= limit or now - self._climate_at >= limit

    async def _async_append_samples(self, home: HomeInputs) -> None:
        """Sample the steps completed since the last sample; add their cost.

        The cost counts the HVAC and the dehumidifier energy of each step; each
        step also advances the baseline (see `_add_baseline_cost`).
        """
        end = step_floor(home.now)
        start = self._sampled_until or end - STEP
        start = max(start, end - MAX_SAMPLE_GAP)
        if end <= start:
            return
        new = await self.sampler.async_take(start, end)
        self._sampled_until = end
        if not new:
            return
        for sample in new:
            home.add_cost(
                sample.t,
                sample.e_cool + sample.e_heat,
                home.price_at(sample.t),
                self.zone_id,
                sample.e_dehum,
            )
            try:
                self._add_baseline_cost(sample, home.price_at(sample.t))
            except Exception:  # noqa: BLE001 - a cost estimate must never change HVAC behaviour
                _LOGGER.warning(
                    "Zone %s: could not add the Est. saved cost", self.name, exc_info=True
                )
        cutoff = home.now - SAMPLE_RETENTION
        self.samples = [s for s in self.samples if s.t >= cutoff]
        self._merge_samples(new)
        await self._store.async_save_samples(self.samples)

    @property
    def baseline_includes_dehum(self) -> bool:
        """True when Est. saved counts the dehumidifier: it has a baseline schedule and a model.

        Otherwise the dehumidifier is left out of the baseline and of the actual cost alike.
        """
        return (
            self.dehumidifier is not None
            and self.dehum_baseline is not None
            and self.hparams is not None
        )

    def saved_today(self) -> float | None:
        """What the zone saved today against its baseline; None without a baseline."""
        if self.baseline is None:
            return None
        return self._monitor.zone_saved_today(self.zone_id)

    def _add_baseline_cost(self, sample: Sample, price: float) -> None:
        """Run the baseline one step on the sampled step; add its cost if the step is today.

        The baseline's own temperature (and RH) starts the local day at the
        real ones and then follows its own simulation. Nothing runs without a
        baseline or a thermal model. The baseline keeps running in shadow
        mode, where it should sit near the actual cost.

        The actual cost of the same step that it is compared with goes to the
        monitor alongside: the dehumidifier's only when this step's baseline
        simulated one, so the two sides always cover the same steps.
        """
        if self.baseline is None or self.params is None:
            return
        local = dt_util.as_local(sample.t)
        cell = (local.weekday() >= 5, local.hour)
        if self.baseline_t is None or self._baseline_day != local.date():
            self.baseline_t, self.baseline_rh = sample.t_in, sample.rh_in
            mass = stored_heat([s for s in self.samples if s.t <= sample.t])
            self.baseline_m = sample.t_in if mass is None else mass
            self._baseline_day = local.date()
        e_cool, e_heat, t_next = baseline_step(
            self.params,
            self.baseline_t,
            sample.t_out,
            self.baseline.cool[cell],
            self.baseline.heat[cell],
            self.baseline_m,
        )
        e_dehum = 0.0
        dehum_ran = False
        rh_next = self.baseline_rh
        if self.baseline_includes_dehum:
            assert self.dehum_baseline is not None
            if self.baseline_rh is None:
                self.baseline_rh = rh_next = sample.rh_in
            if self.baseline_rh is not None:
                try:
                    e_dehum, rh_next = baseline_dehum_step(
                        self.hparams,
                        self.baseline_rh,
                        self.baseline_t,
                        sample.dew_out,
                        e_cool,
                        self.dehum_baseline.target[cell],
                        self.dehum_baseline.on[cell],
                        self._dehum_step_kwh(),
                        self.unit,
                    )
                    dehum_ran = True
                except ValueError as err:
                    _LOGGER.debug("Zone %s: baseline RH step failed: %s", self.name, err)
                    e_dehum, rh_next = 0.0, self.baseline_rh
        self.baseline_t, self.baseline_rh = t_next, rh_next
        self.baseline_m = next_mass(self.baseline_m, t_next)
        if local.date() == dt_util.now().date():
            actual = sample.e_cool + sample.e_heat + (sample.e_dehum if dehum_ran else 0.0)
            self._monitor.add_baseline_cost(
                self.zone_id, (e_cool + e_heat + e_dehum) * price, actual * price
            )

    def _update_occupancy(self, home: HomeInputs) -> bool:
        """Update the occupied flag; True if the zone just became occupied."""
        was = self.occupied
        self.occupied = self._occupancy.update(
            home.now_local, any_on(self._hass, self.occupancy_sensors), self.settings
        )
        if was != self.occupied:
            self._state_dirty = True
        return self.occupied and not was

    def _check_pause(self, now: datetime) -> bool:
        """True while paused; an ended pause is cleared and the next write is urgent."""
        if self.held_off:
            return True
        if self.pause_until is None:
            return False
        if now < self.pause_until:
            return True
        self.pause_until = None
        self._pause_ended = True
        self._urgent = True
        self._state_dirty = True
        return False

    # --- planning ---

    def _current_limits(self, home: HomeInputs) -> ComfortLimits:
        """The limits now: the setback limits while unoccupied."""
        return self._limits(home.now_local, home)

    def _limits(self, local: datetime, home: HomeInputs) -> ComfortLimits:
        """The limits at `local`, set back while the zone is unoccupied."""
        normal = limits_at(self.settings, local)
        if self.occupied or home.t_out_now is None:
            return normal
        minutes = self.cfg.get(CONF_RECOVERY_MIN)
        recovery = timedelta(minutes=DEFAULT_RECOVERY_MIN if minutes is None else minutes)
        return setback_limits(
            normal,
            limits_at(self.settings, local, occupied=False),
            self._plan_params,
            home.t_out_now,
            recovery,
            self.unit,
            stored_heat(self.samples),
        )

    async def _async_plan(self, home: HomeInputs, climate: State | None) -> Plan:
        """Plan the horizon in the executor.

        While unoccupied, the first SETBACK_STEPS steps get the setback
        limits; the rest assume the zone is occupied again.
        """
        assert self.t_in is not None and self._caps is not None
        zone = home.start.tzinfo
        start_utc = dt_util.as_utc(home.start)
        times = [(start_utc + k * STEP).astimezone(zone) for k in range(HORIZON_STEPS)]
        limits = [limits_at(self.settings, t) for t in times]
        for k in range(SETBACK_STEPS):
            limits[k] = self._limits(times[k], home)
        last = self.climate.last_written
        prev_mode = last.mode if last is not None else (climate.state if climate else None)
        inp = PlanInput(
            start=home.start,
            t_in=self.t_in,
            params=self._plan_params,
            t_out=list(home.t_out),
            prices=list(home.prices),
            limits=limits,
            unit=self.unit,
            precondition_limit=self.settings.precondition_limit,
            supports_range=self._caps.supports_range,
            min_gap=self._caps.min_gap,
            prev_mode=prev_mode if prev_mode in ("cool", "heat", "heat_cool") else None,
            mass=stored_heat(self.samples),
        )
        return await self._hass.async_add_executor_job(plan_zone, inp)

    @property
    def regime(self) -> Regime:
        """What the plan does in the next hour: "cool", "heat" or "idle"."""
        if self.plan is None:
            return "idle"
        steps = self.plan.steps[:REGIME_STEPS]
        if any(s.e_cool > 0 for s in steps):
            return "cool"
        if any(s.e_heat > 0 for s in steps):
            return "heat"
        return "idle"

    def snapshot(self) -> ZoneSnapshot | None:
        """The zone for the window advice; None while stale or without a reading."""
        if self.t_in is None or self.status == ZoneStatus.STALE_DATA:
            return None
        return ZoneSnapshot(self.zone_id, self.t_in, self.rh_in, self.limits_now, self.regime)

    # --- writing ---

    def _humidity_targets(self, plan: Plan, prices: list[float]) -> None:
        """Work out the plan's humidity-adjusted high, low fan and dehumidifier run."""
        self._plan_high, self._low_fan, self._run_dehum = plan.high, False, False
        if self.rh_in is None:
            return
        goal = self.limits_now.humidity_goal
        if self.dehumidifier is not None:
            cheapest = min(prices[:CHEAP_STEPS])
            self._run_dehum = dehumidifier_should_run(self.rh_in, goal, prices[0], cheapest)
        else:
            self._plan_high, self._low_fan = hvac_dehumidify_adjust(
                self.rh_in, goal, self.regime == "cool", plan.high, self.settings
            )

    def _predict_rh(
        self, plan: Plan, dew_out: list[float | None], *, dehum_on: bool
    ) -> list[float | None]:
        """The indoor RH (%) predicted at each plan step, rolled forward from `rh_in`.

        Step k feeds its interval-mean indoor temperature (t_pred[k] +
        t_pred[k+1]) / 2, as the humidity model is fitted (the last step:
        t_pred[k] alone), its planned cooling energy and the forecast dew
        point (None leaves the outdoor term out). The dehumidifier energy is
        one running step for step 0 when `dehum_on` (what the dehumidifier
        will actually do now) and 0 after. All None without an RH reading or
        a humidity model (a flat line would look like a prediction); a
        ValueError leaves the remaining steps None.
        """
        steps = plan.steps
        if self.rh_in is None or self.hparams is None:
            return [None] * len(steps)
        e_dehum = self._dehum_step_kwh() if dehum_on else 0.0
        out: list[float | None] = []
        rh = self.rh_in
        try:
            for k, step in enumerate(steps):
                out.append(rh)
                dew = dew_out[k] if k < len(dew_out) else None
                t_mean = step.t_pred
                if k + 1 < len(steps):
                    t_mean = (step.t_pred + steps[k + 1].t_pred) / 2
                rh = predict_rh(
                    self.hparams,
                    rh,
                    t_mean,
                    dew,
                    step.e_cool,
                    e_dehum if k == 0 else 0.0,
                    self.unit,
                )
        except ValueError as err:
            _LOGGER.debug("Zone %s: RH prediction stopped at step %d: %s", self.name, k, err)
            out += [None] * (len(steps) - len(out))
        return out

    def _dehum_step_kwh(self) -> float:
        """The dehumidifier's energy over one step while running (kWh).

        From its rated watts; without them, the 90th percentile of the recent
        sampled steps in which it ran (an estimate of a full step: a step it
        ran only part of lowers the mean); else 0.
        """
        rated = finite_float(self.cfg.get(CONF_DEHUM_RATED_W))
        if rated is not None and rated > 0:
            return rated / 1000.0 * (STEP / timedelta(hours=1))
        used = [s.e_dehum for s in self.samples[-SEED_BELOW:] if s.e_dehum > 0]
        return float(np.percentile(used, DEHUM_STEP_PERCENTILE)) if used else 0.0

    def _band_high(self, plan: Plan) -> float:
        return plan.high if self._plan_high is None else self._plan_high

    @property
    def band(self) -> tuple[float, float] | None:
        """The band the plan applies now: (low, humidity-adjusted high); None without a plan."""
        if self.plan is None:
            return None
        return self.plan.low, self._band_high(self.plan)

    async def _async_act(self, plan: Plan, *, urgent: bool) -> None:
        """Write the plan's band, then the fan and dehumidifier, then the fan mode."""
        high = self._band_high(plan)
        if self.shadow:
            self._log_would_set(plan.hvac_mode, plan.low, high, plan.reason)
            return
        urgent = urgent or self._urgent
        protect = self._protecting()
        if await self.climate.apply(plan.hvac_mode, plan.low, high, urgent=urgent, protect=protect):
            self._acted = True
        self._urgent = False
        if self.fan is not None and self.dehumidifier is None:
            await self.fan.set_low(self._low_fan)
        if self.dehumidifier is not None:
            await self.dehumidifier.set(self._run_dehum, self.limits_now.humidity_goal)
        await self.climate.ensure_fan_not_always_on()

    def _protecting(self) -> bool:
        """True when a write now protects comfort: it skips the write interval.

        That is while the indoor temperature is outside the current limits, or
        the plan says comfort is at risk. The minimum-change check still
        applies, so a zone that stays at risk does not rewrite the same band.
        """
        limits = self.limits_now
        t_in = self.t_in
        outside = t_in is not None and not limits.min_temp <= t_in <= limits.max_temp
        return outside or self.comfort_at_risk

    async def async_apply_plan(self) -> None:
        """Urgently write the current plan's band (after the windows close).

        The band is the one the cycle writes: the high is humidity-adjusted.
        A write made consumes the urgent flag, as in the cycle.
        """
        if self.plan is None or not self._in_control or self.status in (
            ZoneStatus.STALE_DATA,
            ZoneStatus.ERROR,
            ZoneStatus.PAUSED_MANUAL,
        ):
            return
        if await self.climate.apply(
            self.plan.hvac_mode, self.plan.low, self._band_high(self.plan), urgent=True
        ):
            self._urgent = False

    async def async_after_windows(self, now_local: datetime) -> None:
        """The windows closed: write the plan's band, or the safe band while stale or in error.

        Nothing while a manual-change pause runs (a hand change made while the
        windows were open stands).
        """
        if self.is_paused(now_local):
            return
        if self.status in (ZoneStatus.STALE_DATA, ZoneStatus.ERROR):
            await self._async_hold_safe(self._in_control, now_local, False)
        else:
            await self.async_apply_plan()

    def _held_off(self, now_local: datetime) -> bool:
        """True while the house or the zone's windows are open or a manual pause runs."""
        return self.own_windows_open() or self.is_paused(now_local)

    async def _async_hold_safe(self, control: bool, now_local: datetime, home_open: bool) -> None:
        """Write the safe band once per hold (retried while it is not written).

        Not while the house or the zone's windows are open or the zone is paused
        for a manual change: those keep the HVAC as it is.
        """
        if not control or self._safe_written:
            return
        if home_open or self._held_off(now_local):
            return
        try:
            self._safe_written = await self.async_write_safe(now_local)
            if self._safe_written and not self.shadow:
                self._acted = True
        except Exception:  # noqa: BLE001 - the safe band write is itself guarded
            _LOGGER.exception("Zone %s: could not write the safe band", self.name)

    async def async_write_safe(self, now_local: datetime) -> bool:
        """Write (or, in shadow, log) the safe band; True if it was written."""
        limits = limits_at(self.settings, now_local)
        t_in = self.t_in if self.t_in is not None else (limits.min_temp + limits.max_temp) / 2
        if self.shadow:
            if self._caps is not None:
                mode, low, high = safe_band(
                    limits, self._caps.supports_range, t_in, self._caps.min_gap, self.unit
                )
                self._log_would_set(mode, low, high, REASON_SAFE)
            return True
        return await self.climate.apply_safe(limits, t_in)

    def _log_would_set(self, mode: str, low: float, high: float, reason: str) -> None:
        """Shadow mode: log the write that would be made, once per change."""
        key = (mode, low, high)
        if key == self._shadow_logged:
            return
        self._shadow_logged = key
        async_log_entry(
            self._hass,
            TITLE,
            ascii_text(
                f"{TITLE} {self.name}: would set {fmt_value(low)}-{fmt_value(high)} ({reason})"
            ),
            DOMAIN,
        )

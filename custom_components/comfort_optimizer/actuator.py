"""Device writes: the only code that changes a zone's climate, fan or dehumidifier.

Units. Every temperature the climate actuator takes or returns (low, high,
`last_written`, ClimateCaps) is in the home's unit; climate attributes and
`climate.set_temperature` use HA's system unit. Values are converted at the
boundary with TemperatureConverter. Setpoints are clamped, rounded and kept
`min_gap` apart in the system unit, on the thermostat's own step grid
(`target_temp_step`, else HA's default display precision: 1 F or 0.1 C), so
what is sent is what the thermostat accepts and shows.

Failures. A climate service call that raises HomeAssistantError is retried
once at once; if the retry fails too, the repair issue
`write_not_applied_<zone_id>` is raised and no further climate call is made
until `new_cycle()`. `verify()` (the next cycle) checks the last write against
the state, retries a mismatch once, and raises the issue if it still does not
match on a later cycle. Any verified write removes the issue. A failed or
skipped write is therefore never silent.

Unavailable, unknown or missing entities are never written to.
"""

from __future__ import annotations

import logging
import math
import re
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.climate.const import (
    ATTR_FAN_MODE,
    ATTR_FAN_MODES,
    ATTR_HVAC_MODE,
    ATTR_HVAC_MODES,
    ATTR_MAX_TEMP,
    ATTR_MIN_TEMP,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ATTR_TARGET_TEMP_STEP,
    DEFAULT_MAX_TEMP,
    DEFAULT_MIN_TEMP,
    SERVICE_SET_FAN_MODE,
    SERVICE_SET_HVAC_MODE,
    SERVICE_SET_TEMPERATURE,
    ClimateEntityFeature,
)
from homeassistant.components.climate.const import DOMAIN as CLIMATE_DOMAIN
from homeassistant.components.fan.const import (
    ATTR_PERCENTAGE,
    ATTR_PERCENTAGE_STEP,
    SERVICE_SET_PERCENTAGE,
)
from homeassistant.components.fan.const import DOMAIN as FAN_DOMAIN
from homeassistant.components.humidifier.const import (
    ATTR_HUMIDITY,
    ATTR_MAX_HUMIDITY,
    ATTR_MIN_HUMIDITY,
    SERVICE_SET_HUMIDITY,
)
from homeassistant.components.select.const import ATTR_OPTIONS
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_OPTION,
    ATTR_SUPPORTED_FEATURES,
    ATTR_TEMPERATURE,
    PRECISION_TENTHS,
    PRECISION_WHOLE,
    SERVICE_SELECT_OPTION,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter, TemperatureDeltaConverter

from .const import (
    CONF_CLIMATE,
    CONF_MIN_GAP,
    CONF_WRITE_MIN_CHANGE,
    CONF_WRITE_MIN_INTERVAL_MIN,
    DEFAULT_MIN_GAP_F,
    DEFAULT_WRITE_MIN_CHANGE_F,
    DEFAULT_WRITE_MIN_INTERVAL_MIN,
    DOMAIN,
)
from .core.comfort import temp_delta
from .core.planner import MODE_COOL, MODE_HEAT, MODE_HEAT_COOL, safe_band
from .core.types import ComfortLimits
from .core.validation import UNIT_C, UNIT_F, finite_float
from .settings import core_unit

_LOGGER = logging.getLogger(__name__)

MODE_OFF = "off"
ISSUE_WRITE_NOT_APPLIED = "write_not_applied"
# Fan modes that replace an always-on fan mode, in order of preference.
FAN_AUTO_MODES = ("auto", "schedule", "auto_low")
# The fan percentage of "low".
FAN_LOW_PERCENTAGE = 33

_NO_STATE = (STATE_UNAVAILABLE, STATE_UNKNOWN)
# The setpoint step without target_temp_step: HA's default climate display
# precision (PRECISION_WHOLE on a F system, PRECISION_TENTHS on a C one), in
# the system unit.
_DEFAULT_STEP = {UNIT_F: PRECISION_WHOLE, UNIT_C: PRECISION_TENTHS}
# Floating-point slack for temperature comparisons.
_EPS = 1e-9
# Our own contexts kept to recognise our writes (a few cycles' worth).
_CONTEXTS_KEPT = 32
# Fan modes split on non-letters into these tokens count as "always on".
_ALWAYS_ON_TOKENS = frozenset({"on", "always"})
# Remembered fan state "off" (before set_low(True)).
_FAN_WAS_OFF = "off"


def _known_state(hass: HomeAssistant, entity_id: str) -> State | None:
    """The entity's state, or None while it is missing, unavailable or unknown."""
    state = hass.states.get(entity_id)
    if state is None or state.state in _NO_STATE:
        return None
    return state


class _WarnOnce:
    """Log each distinct warning once per actuator (not on every cycle)."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def __call__(self, key: str, msg: str, *args: Any) -> None:
        if key not in self._seen:
            self._seen.add(key)
            _LOGGER.warning(msg, *args)


# --- climate -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Setpoints:
    """A climate write, in the home unit.

    `low` is the heating setpoint and `high` the cooling setpoint; a value the
    write did not set is None ("cool" sets only high, "heat" only low, "off"
    and a mode-only write neither).
    """

    mode: str
    low: float | None
    high: float | None


@dataclass(frozen=True, slots=True)
class _Device:
    """A climate's limits and step, in the system unit."""

    min_temp: float
    max_temp: float
    step: float


def _device(state: State, system_unit: str) -> _Device:
    attrs = state.attributes
    min_temp = finite_float(attrs.get(ATTR_MIN_TEMP))
    max_temp = finite_float(attrs.get(ATTR_MAX_TEMP))
    # ClimateEntity's own defaults (in C) when the attributes are missing.
    if min_temp is None:
        min_temp = TemperatureConverter.convert(
            DEFAULT_MIN_TEMP, UnitOfTemperature.CELSIUS, system_unit
        )
    if max_temp is None:
        max_temp = TemperatureConverter.convert(
            DEFAULT_MAX_TEMP, UnitOfTemperature.CELSIUS, system_unit
        )
    display = _DEFAULT_STEP[core_unit(system_unit)]
    step = finite_float(attrs.get(ATTR_TARGET_TEMP_STEP))
    if step is None or step <= 0:
        # Without a step HA shows the setpoints at its default display
        # precision for the unit (whole F, tenths of C), so write on that grid.
        step = display
    # HA shows the limits rounded to its display precision, possibly outward
    # (a native 32 C shows as 90 F). Shrink them by half the coarser of the
    # step and that precision (a 0.1 step on a whole-degree display can be
    # 0.5 out), then round them inward onto the grid, so a clamped value
    # stays inside the native range; unless that would make them cross.
    margin = max(step, display) / 2
    lo = _ceil_step(min_temp + margin, step)
    hi = _floor_step(max_temp - margin, step)
    if lo <= hi:
        min_temp, max_temp = lo, hi
    return _Device(min_temp, max_temp, step)


def _zone_min_gap(zone_cfg: Mapping[str, Any], unit: str) -> float:
    gap = zone_cfg.get(CONF_MIN_GAP)
    return temp_delta(unit, DEFAULT_MIN_GAP_F) if gap is None else float(gap)


@dataclass(frozen=True, slots=True)
class ClimateCaps:
    """What a climate entity accepts, in the home unit.

    `step` is the setpoint step (the entity's `target_temp_step`, else HA's
    default display precision: 1 F or 0.1 C), converted to the home unit.
    `min_temp`/`max_temp` are shrunk by half the coarser of the step and HA's
    default display precision, and rounded inward onto the step (HA may show
    them rounded outward).
    `min_gap` is the zone's option, else 2 F scaled to the unit.
    """

    supports_range: bool
    modes: tuple[str, ...]
    min_temp: float
    max_temp: float
    min_gap: float
    fan_modes: tuple[str, ...]
    step: float

    @classmethod
    def from_state(
        cls, state: State, zone_cfg: Mapping[str, Any], unit: str, system_unit: str
    ) -> ClimateCaps:
        """Caps from a climate state; `unit` is the home unit, `system_unit` HA's."""
        device = _device(state, system_unit)
        attrs = state.attributes
        features = attrs.get(ATTR_SUPPORTED_FEATURES) or 0
        return cls(
            supports_range=bool(features & ClimateEntityFeature.TARGET_TEMPERATURE_RANGE),
            modes=tuple(str(m) for m in attrs.get(ATTR_HVAC_MODES) or ()),
            min_temp=TemperatureConverter.convert(device.min_temp, system_unit, unit),
            max_temp=TemperatureConverter.convert(device.max_temp, system_unit, unit),
            min_gap=_zone_min_gap(zone_cfg, unit),
            fan_modes=tuple(str(m) for m in attrs.get(ATTR_FAN_MODES) or ()),
            step=TemperatureDeltaConverter.convert(device.step, system_unit, unit),
        )


@dataclass(frozen=True, slots=True)
class _Write:
    """One climate service call and the setpoints it records."""

    service: str
    data: dict[str, Any]
    record: Setpoints


def _round_step(x: float, step: float) -> float:
    """Nearest multiple of `step` (halves round up), without float noise."""
    return round(math.floor(x / step + 0.5) * step, 10)


def _floor_step(x: float, step: float) -> float:
    return round(math.floor(x / step + _EPS) * step, 10)


def _ceil_step(x: float, step: float) -> float:
    return round(math.ceil(x / step - _EPS) * step, 10)


def _is_always_on(fan_mode: str) -> bool:
    return bool(_ALWAYS_ON_TOKENS & set(re.split(r"[^a-z]+", fan_mode.lower())))


class ClimateActuator:
    """Writes one zone's climate entity.

    Call `new_cycle()` at the start of every cycle, `verify()` on the cycle
    after a write, and `is_manual_change()` on every climate state change.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        zone_cfg: Mapping[str, Any],
        unit: str,
        *,
        zone_id: str,
        zone_name: str,
    ) -> None:
        self._hass = hass
        self._zone_cfg = zone_cfg
        self._entity_id: str = zone_cfg[CONF_CLIMATE]
        self._unit = core_unit(unit)
        self._zone_name = zone_name
        self._issue_id = f"{ISSUE_WRITE_NOT_APPLIED}_{zone_id}"
        change = zone_cfg.get(CONF_WRITE_MIN_CHANGE)
        self._min_change = (
            temp_delta(self._unit, DEFAULT_WRITE_MIN_CHANGE_F) if change is None else float(change)
        )
        interval = zone_cfg.get(CONF_WRITE_MIN_INTERVAL_MIN)
        self._min_interval = timedelta(
            minutes=DEFAULT_WRITE_MIN_INTERVAL_MIN if interval is None else interval
        )
        self._warn = _WarnOnce()
        self._contexts: deque[str] = deque(maxlen=_CONTEXTS_KEPT)
        self._last: _Write | None = None
        self._written_at: datetime | None = None
        # The last write is not verified yet (and not seen as a manual change).
        self._pending = False
        # verify() has already retried the last write once.
        self._retried = False
        # A call failed twice this cycle: no more climate calls until new_cycle().
        self._locked = False
        # A call failed twice and nothing was written since.
        self._unapplied = False
        # The mode before pause_for_windows(), until resume_after_windows() or
        # a new apply() supersedes the pause.
        self._paused_mode: str | None = None
        # The device was seen reading off since the last write, an "off".
        self._off_seen = False

    @property
    def last_written(self) -> Setpoints | None:
        """The setpoints of the last successful write, in the home unit."""
        return None if self._last is None else self._last.record

    @property
    def written_at(self) -> datetime | None:
        """When the last successful climate write was made (UTC), or None."""
        return self._written_at

    def new_cycle(self) -> None:
        """Start a new cycle: climate calls are allowed again after a failure."""
        self._locked = False

    # --- public writes ---

    async def apply(
        self,
        mode: str,
        low: float,
        high: float,
        *,
        urgent: bool = False,
        protect: bool = False,
    ) -> bool:
        """Write `mode` with `low`/`high` (home unit). True if a call was made.

        Skipped unless `urgent`, or the setpoints changed by at least
        write_min_change (a mode change counts) and write_min_interval_min has
        passed since the last write. A comfort-protecting write (`protect`)
        skips only the interval: it still needs that change. The first write,
        the first after a mode-only write, and any write after a failed call
        are never skipped.
        """
        if self._locked or (state := _known_state(self._hass, self._entity_id)) is None:
            return False
        caps = self._caps(state)
        write = self._target(state, caps, mode, low, high)
        if write is None:
            return False
        # After a failed call the skip rule compares against a write that is
        # no longer wanted: send anyway, so the issue can clear.
        if not urgent and not self._unapplied and self._skip(write.record, protect=protect):
            return False
        if not await self._send(write, new=True):
            return False
        # This write supersedes a windows pause: its stored mode is stale.
        self._paused_mode = None
        return True

    async def apply_safe(self, limits: ComfortLimits, t_in: float) -> bool:
        """Urgently write `planner.safe_band` for `limits`. True if a call was made."""
        if self._locked or (state := _known_state(self._hass, self._entity_id)) is None:
            return False
        if self._left_off_by_someone(state):
            return False
        caps = self._caps(state)
        mode, low, high = safe_band(limits, caps.supports_range, t_in, caps.min_gap, self._unit)
        return await self.apply(mode, low, high, urgent=True)

    def _left_off_by_someone(self, state: State) -> bool:
        """True if the device reads off and the "off" is not ours.

        The planner never writes "off"; the windows pause does, and it is
        recorded as the last write. A write still pending may not show yet.
        A device someone turned off stays off: the safe band is a comfort
        fallback, not a reason to start the HVAC.
        """
        if state.state != MODE_OFF or self._pending:
            return False
        return self._last is None or self._last.record.mode != MODE_OFF

    async def verify(self) -> bool:
        """Check the last write against the state (call it on the next cycle).

        True if it matches within half a step, or if a mismatch was just
        retried (once, urgently). False if the entity is unavailable, calls
        are locked this cycle, or the write is still not applied after the
        retry: then the repair issue is raised and the write counts as given
        up on (no longer pending, so manual changes are seen again).

        With nothing pending: an open issue is removed once the state shows
        the last write (unless a later call failed); True unless an issue is
        still open.
        """
        if self._locked or (state := _known_state(self._hass, self._entity_id)) is None:
            return False
        if self._last is None:
            return not self._issue_open()
        matches = self._matches(state, self._caps(state))
        if not self._pending:
            if not self._issue_open():
                return True
            if matches and not self._unapplied:
                ir.async_delete_issue(self._hass, DOMAIN, self._issue_id)
                return True
            return False
        if matches:
            self._pending = False
            self._retried = False
            ir.async_delete_issue(self._hass, DOMAIN, self._issue_id)
            return True
        if self._retried:
            _LOGGER.warning(
                "Zone %s: %s still does not show the settings written to it",
                self._zone_name,
                self._entity_id,
            )
            self._pending = False
            self._raise_issue()
            return False
        self._retried = True
        _LOGGER.info(
            "Zone %s: %s does not show the settings written to it; writing them again",
            self._zone_name,
            self._entity_id,
        )
        return await self._send(self._last, new=False)

    def observe(self, state: State) -> None:
        """Note a new climate state, in or out of control.

        Records that the device read off after an "off" was written, so a
        later return to the old mode is known to be a hand change and not a
        device that never showed the "off".
        """
        if (
            state.state == MODE_OFF
            and self._last is not None
            and self._last.record.mode == MODE_OFF
        ):
            self._off_seen = True

    def is_manual_change(self, state: State) -> bool:
        """True if `state` shows a mode or setpoints someone else set.

        False with nothing written, while the last write is not yet verified
        (a cloud thermostat may still show old values), for a state in a
        context of ours, and for an unavailable or unknown state.
        """
        if self._last is None or self._pending or state.state in _NO_STATE:
            return False
        if self._is_ours(state.context):
            return False
        return not self._matches(state, self._caps(state))

    def adopt_state(self) -> bool:
        """Take the device's current settings as the last write, with no call.

        Used when control was regained but nothing was written: later
        changes are judged as manual against what the device shows now. The
        adopted write is not pending (nothing to verify) and keeps the time
        of the last real write. False (nothing changed) while the entity is
        unavailable, unknown or missing, and while a write is pending: that
        write keeps its verify and retry (a cloud thermostat may not show it
        yet, and a write the device ignored must still raise the issue).
        """
        if self._pending:
            return False
        if (state := _known_state(self._hass, self._entity_id)) is None:
            return False
        mode = state.state

        def shown(attr: str) -> float | None:
            number = finite_float(state.attributes.get(attr))
            return None if number is None else self._to_home(number)

        low: float | None = None
        high: float | None = None
        if mode == MODE_HEAT_COOL:
            low, high = shown(ATTR_TARGET_TEMP_LOW), shown(ATTR_TARGET_TEMP_HIGH)
        elif mode == MODE_COOL:
            high = shown(ATTR_TEMPERATURE)
        elif mode == MODE_HEAT:
            low = shown(ATTR_TEMPERATURE)
        self._last = _Write(
            SERVICE_SET_HVAC_MODE, {ATTR_HVAC_MODE: mode}, Setpoints(mode, low, high)
        )
        self._pending = False
        self._retried = False
        self._off_seen = False
        return True

    async def pause_for_windows(self) -> str | None:
        """Turn the climate off for open windows; return the mode to resume.

        That is the mode it had, once the "off" is written; if it already
        reads off, the mode stored by an earlier pause not yet resumed, else
        "off" (and no call is made). None when it was not turned off: the
        entity is unavailable, calls are locked this cycle, the call failed,
        or it has no "off" mode (one warning). Nothing is stored then, so
        the caller's next pause tries again. While an earlier "off" is
        still being verified and the device still shows the mode it had
        (it may not show the "off" yet), no call is made either: verify()
        retries it and raises the issue if the device ignores it. A device
        showing another mode, or seen reading off since (see `observe`), was
        turned on by hand and is turned off again.
        """
        state = _known_state(self._hass, self._entity_id)
        if state is None:
            return None
        prev = state.state
        if prev == MODE_OFF:
            return self._paused_mode if self._paused_mode is not None else MODE_OFF
        if (
            self._pending
            and self._last is not None
            and self._last.record.mode == MODE_OFF
            and prev == self._paused_mode
            and not self._off_seen
        ):
            return prev
        if MODE_OFF not in self._caps(state).modes:
            self._warn_mode(MODE_OFF)
            return None
        if self._locked or not await self._send(self._mode_write(MODE_OFF), new=True):
            return None
        self._paused_mode = prev
        return prev

    async def resume_after_windows(self, prev_mode: str) -> None:
        """Urgently set `prev_mode` again; the next apply() sets the temperatures."""
        if self._locked or (state := _known_state(self._hass, self._entity_id)) is None:
            return
        self._paused_mode = None
        if prev_mode != MODE_OFF and prev_mode not in self._caps(state).modes:
            self._warn_mode(prev_mode)
            return
        await self._send(self._mode_write(prev_mode), new=True)

    async def ensure_fan_not_always_on(self) -> None:
        """Replace an always-on fan mode with auto, schedule or auto_low."""
        if self._locked or (state := _known_state(self._hass, self._entity_id)) is None:
            return
        fan_mode = state.attributes.get(ATTR_FAN_MODE)
        if not isinstance(fan_mode, str) or not _is_always_on(fan_mode):
            return
        available = {m.lower(): m for m in self._caps(state).fan_modes}
        for wanted in FAN_AUTO_MODES:
            if wanted in available:
                await self._call(SERVICE_SET_FAN_MODE, {ATTR_FAN_MODE: available[wanted]})
                return
        self._warn(
            "fan_mode",
            "Zone %s: %s has fan mode %s, which keeps the fan always on, and no auto, "
            "schedule or auto_low fan mode to replace it with",
            self._zone_name,
            self._entity_id,
            fan_mode,
        )

    # --- targets ---

    def _caps(self, state: State) -> ClimateCaps:
        return ClimateCaps.from_state(state, self._zone_cfg, self._unit, self._system_unit)

    @property
    def _system_unit(self) -> str:
        return self._hass.config.units.temperature_unit

    def _to_system(self, value: float) -> float:
        return TemperatureConverter.convert(value, self._unit, self._system_unit)

    def _to_home(self, value: float) -> float:
        return TemperatureConverter.convert(value, self._system_unit, self._unit)

    def _mode_write(self, mode: str) -> _Write:
        return _Write(SERVICE_SET_HVAC_MODE, {ATTR_HVAC_MODE: mode}, Setpoints(mode, None, None))

    def _warn_mode(self, mode: str) -> None:
        self._warn(
            f"mode:{mode}",
            "Zone %s: %s does not support HVAC mode %s; not writing it",
            self._zone_name,
            self._entity_id,
            mode,
        )

    def _target(
        self, state: State, caps: ClimateCaps, mode: str, low: float, high: float
    ) -> _Write | None:
        """The call for `mode` with low/high clamped, rounded and kept apart."""
        if mode not in caps.modes or (mode == MODE_HEAT_COOL and not caps.supports_range):
            self._warn_mode(mode)
            return None
        if mode == MODE_OFF:
            return self._mode_write(mode)
        device = _device(state, self._system_unit)
        if mode == MODE_HEAT_COOL:
            gap = TemperatureDeltaConverter.convert(caps.min_gap, self._unit, self._system_unit)
            sys_low = self._fit(device, self._to_system(low))
            sys_high = self._fit(device, self._to_system(high))
            sys_low, sys_high = self._band(device, sys_low, sys_high, gap)
            data = {
                ATTR_HVAC_MODE: mode,
                ATTR_TARGET_TEMP_LOW: sys_low,
                ATTR_TARGET_TEMP_HIGH: sys_high,
            }
            record = Setpoints(mode, self._to_home(sys_low), self._to_home(sys_high))
        elif mode in (MODE_COOL, MODE_HEAT):
            sys_temp = self._fit(device, self._to_system(high if mode == MODE_COOL else low))
            data = {ATTR_HVAC_MODE: mode, ATTR_TEMPERATURE: sys_temp}
            home_temp = self._to_home(sys_temp)
            record = Setpoints(
                mode,
                home_temp if mode == MODE_HEAT else None,
                home_temp if mode == MODE_COOL else None,
            )
        else:
            # A mode without setpoints (fan_only, dry, auto, ...): the mode only.
            return self._mode_write(mode)
        return _Write(SERVICE_SET_TEMPERATURE, data, record)

    @staticmethod
    def _fit(device: _Device, value: float) -> float:
        """`value` clamped into the caps and rounded to the step (never past a cap)."""
        value = min(max(value, device.min_temp), device.max_temp)
        return min(max(_round_step(value, device.step), device.min_temp), device.max_temp)

    def _band(self, device: _Device, low: float, high: float, gap: float) -> tuple[float, float]:
        """[low, high] widened to `gap` about its midpoint, kept inside the caps."""
        if high - low >= gap - _EPS:
            return low, high
        if device.max_temp - device.min_temp < gap - _EPS:
            self._warn(
                "caps_gap",
                "Zone %s: the temperature range of %s is narrower than its minimum gap; "
                "writing the whole range",
                self._zone_name,
                self._entity_id,
            )
            return device.min_temp, device.max_temp
        mid = (low + high) / 2
        low = _floor_step(mid - gap / 2, device.step)
        high = _ceil_step(mid + gap / 2, device.step)
        if low < device.min_temp:
            low, high = device.min_temp, high + (device.min_temp - low)
        if high > device.max_temp:
            low, high = max(low - (high - device.max_temp), device.min_temp), device.max_temp
        return low, high

    def _skip(self, record: Setpoints, *, protect: bool = False) -> bool:
        """True if a non-urgent write of `record` should wait.

        It waits when it changes too little, or (unless `protect`) when the
        last write is newer than the minimum interval.
        """
        if self._last is None or self._written_at is None:
            return False
        last = self._last.record
        if (record.low is not None and last.low is None) or (
            record.high is not None and last.high is None
        ):
            # The last write set no temperatures (the mode only): never skipped.
            return False
        changed = record.mode != last.mode or any(
            new is not None and old is not None and abs(new - old) >= self._min_change - _EPS
            for new, old in ((record.low, last.low), (record.high, last.high))
        )
        if not changed:
            return True
        return not protect and dt_util.utcnow() - self._written_at < self._min_interval

    # --- state checks ---

    def _matches(self, state: State, caps: ClimateCaps) -> bool:
        """True if `state` shows the last write within half a step."""
        assert self._last is not None
        record = self._last.record
        if state.state != record.mode:
            return False
        tolerance = caps.step / 2 + _EPS
        if record.mode == MODE_HEAT_COOL:
            shown = (
                (record.low, state.attributes.get(ATTR_TARGET_TEMP_LOW)),
                (record.high, state.attributes.get(ATTR_TARGET_TEMP_HIGH)),
            )
        else:
            target = record.high if record.high is not None else record.low
            shown = ((target, state.attributes.get(ATTR_TEMPERATURE)),)
        for want, value in shown:
            if want is None:
                continue
            number = finite_float(value)
            if number is None or abs(self._to_home(number) - want) > tolerance:
                return False
        return True

    def _is_ours(self, context: Context) -> bool:
        return context.id in self._contexts or (
            context.parent_id is not None and context.parent_id in self._contexts
        )

    # --- calls ---

    async def _send(self, write: _Write, *, new: bool) -> bool:
        """Make `write`'s call; on success record it as the last write.

        `new` is False for verify()'s retry, which keeps the retry spent.
        The "off seen" mark is decided after the call: the device may show
        an "off" during its own call, and a retry of the same "off" keeps an
        earlier sighting.
        """
        if not await self._call(write.service, write.data):
            return False
        same_off = not new and self._off_seen
        self._last = write
        self._written_at = dt_util.utcnow()
        self._pending = True
        self._off_seen = write.record.mode == MODE_OFF and (same_off or self._reads_off())
        if new:
            self._retried = False
        return True

    def _reads_off(self) -> bool:
        state = self._hass.states.get(self._entity_id)
        return state is not None and state.state == MODE_OFF

    async def _call(self, service: str, data: dict[str, Any]) -> bool:
        """A climate service call, retried once; True if it succeeded.

        Success clears a recorded failure (`_unapplied`). If the retry fails
        too, the repair issue is raised and climate calls are locked until
        new_cycle().
        """
        for attempt in (1, 2):
            context = Context()
            self._contexts.append(context.id)
            try:
                await self._hass.services.async_call(
                    CLIMATE_DOMAIN,
                    service,
                    {ATTR_ENTITY_ID: self._entity_id, **data},
                    blocking=True,
                    context=context,
                )
            except HomeAssistantError as err:
                _LOGGER.warning(
                    "Zone %s: climate.%s on %s failed (attempt %d of 2): %s",
                    self._zone_name,
                    service,
                    self._entity_id,
                    attempt,
                    err,
                )
            else:
                self._unapplied = False
                return True
        self._locked = True
        self._unapplied = True
        self._raise_issue()
        return False

    def _issue_open(self) -> bool:
        entry = ir.async_get(self._hass).async_get_issue(DOMAIN, self._issue_id)
        return entry is not None and entry.active

    def _raise_issue(self) -> None:
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            self._issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_WRITE_NOT_APPLIED,
            translation_placeholders={"zone": self._zone_name},
        )


# --- fan -----------------------------------------------------------------------


async def _simple_call(
    hass: HomeAssistant, entity_id: str, service: str, data: dict[str, Any] | None = None
) -> bool:
    """A fan or dehumidifier call; True if it succeeded.

    A failure is logged, not raised (the next cycle tries again).
    """
    domain = entity_id.split(".", 1)[0]
    try:
        await hass.services.async_call(
            domain,
            service,
            {ATTR_ENTITY_ID: entity_id, **(data or {})},
            blocking=True,
            context=Context(),
        )
    except HomeAssistantError as err:
        _LOGGER.warning("%s.%s on %s failed: %s", domain, service, entity_id, err)
        return False
    return True


class FanActuator:
    """Sets a fan `select` or `fan` entity to low and back."""

    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        self._hass = hass
        self._entity_id = entity_id
        self._is_fan = entity_id.split(".", 1)[0] == FAN_DOMAIN
        self._warn = _WarnOnce()
        # select: the option before low. fan: the percentage before low (None
        # if it had none), or _FAN_WAS_OFF.
        self._saved: str | int | None = None
        self._has_saved = False

    async def set_low(self, low: bool) -> None:
        """Set the fan to low (True) or restore what it was before (False)."""
        state = _known_state(self._hass, self._entity_id)
        if state is None:
            return
        if self._is_fan:
            await self._set_fan(state, low)
        else:
            await self._set_select(state, low)

    async def _set_select(self, state: State, low: bool) -> None:
        if low:
            target = self._low_option(state)
            if target is None or state.state == target:
                return
            if not self._has_saved:
                self._saved, self._has_saved = state.state, True
            await _simple_call(
                self._hass, self._entity_id, SERVICE_SELECT_OPTION, {ATTR_OPTION: target}
            )
            return
        if not self._has_saved:
            return
        # Forgotten only once restored, so a failed restore is retried.
        if state.state == self._saved or await _simple_call(
            self._hass, self._entity_id, SERVICE_SELECT_OPTION, {ATTR_OPTION: self._saved}
        ):
            self._saved, self._has_saved = None, False

    def _low_option(self, state: State) -> str | None:
        options = [o for o in state.attributes.get(ATTR_OPTIONS) or () if isinstance(o, str)]
        exact = [o for o in options if o.lower() == "low"]
        partial = [o for o in options if "low" in o.lower()]
        if chosen := (exact or partial):
            return chosen[0]
        self._warn(
            "no_low",
            "%s has no option containing low; the fan is not slowed",
            self._entity_id,
        )
        return None

    async def _set_fan(self, state: State, low: bool) -> None:
        on = state.state == STATE_ON
        percentage = state.attributes.get(ATTR_PERCENTAGE)
        if low:
            # A stepped fan shows the step at or above 33: that is low already.
            shown = finite_float(percentage)
            step = finite_float(state.attributes.get(ATTR_PERCENTAGE_STEP))
            if step is None or step <= 0:
                step = 1.0
            if on and shown is not None and shown <= FAN_LOW_PERCENTAGE + step:
                return
            if not self._has_saved:
                self._saved = percentage if on else _FAN_WAS_OFF
                self._has_saved = True
            await _simple_call(
                self._hass,
                self._entity_id,
                SERVICE_SET_PERCENTAGE,
                {ATTR_PERCENTAGE: FAN_LOW_PERCENTAGE},
            )
            return
        if not self._has_saved:
            return
        saved = self._saved
        restored = True
        if saved == _FAN_WAS_OFF:
            if on:
                restored = await _simple_call(self._hass, self._entity_id, SERVICE_TURN_OFF)
        elif saved is None:
            if not on:
                restored = await _simple_call(self._hass, self._entity_id, SERVICE_TURN_ON)
        elif not on or percentage != saved:
            restored = await _simple_call(
                self._hass, self._entity_id, SERVICE_SET_PERCENTAGE, {ATTR_PERCENTAGE: saved}
            )
        # Forgotten only once restored, so a failed restore is retried.
        if restored:
            self._saved, self._has_saved = None, False


# --- dehumidifier -----------------------------------------------------------------


class DehumidifierActuator:
    """Runs a humidifier-domain dehumidifier to a humidity goal."""

    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        self._hass = hass
        self._entity_id = entity_id
        self._warn = _WarnOnce()

    async def set(self, run: bool, goal: float) -> None:
        """Run (with target `goal`, % RH, if the entity has one) or stop it.

        A goal that is not a finite number makes no call (one warning).
        """
        goal_value = finite_float(goal)
        if goal_value is None:
            self._warn(
                "goal",
                "%s: the humidity goal is not a finite number; not changing it",
                self._entity_id,
            )
            return
        state = _known_state(self._hass, self._entity_id)
        if state is None:
            return
        on = state.state != STATE_OFF
        if not run:
            if on:
                await _simple_call(self._hass, self._entity_id, SERVICE_TURN_OFF)
            return
        current = finite_float(state.attributes.get(ATTR_HUMIDITY))
        if current is not None:
            target = goal_value
            if (low := finite_float(state.attributes.get(ATTR_MIN_HUMIDITY))) is not None:
                target = max(target, low)
            if (high := finite_float(state.attributes.get(ATTR_MAX_HUMIDITY))) is not None:
                target = min(target, high)
            humidity = round(target)
            if humidity != current:
                await _simple_call(
                    self._hass,
                    self._entity_id,
                    SERVICE_SET_HUMIDITY,
                    {ATTR_HUMIDITY: humidity},
                )
        if not on:
            await _simple_call(self._hass, self._entity_id, SERVICE_TURN_ON)

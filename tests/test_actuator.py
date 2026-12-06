"""Tests for the device actuators (actuator.py)."""

from __future__ import annotations

import logging
import math
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.climate import ClimateEntityFeature
from homeassistant.core import Context, HomeAssistant, ServiceCall, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

from custom_components.comfort_optimizer.actuator import (
    ClimateActuator,
    ClimateCaps,
    DehumidifierActuator,
    FanActuator,
    Setpoints,
)
from custom_components.comfort_optimizer.const import (
    CONF_CLIMATE,
    CONF_MIN_GAP,
    CONF_WRITE_MIN_CHANGE,
    CONF_WRITE_MIN_INTERVAL_MIN,
    DOMAIN,
)
from custom_components.comfort_optimizer.core.types import ComfortLimits
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

CLIMATE = "climate.test"
SELECT = "select.test_fan"
FAN = "fan.test"
DEHUM = "humidifier.test"
ZONE_ID = "zone_1"
ZONE_NAME = "Main"
ISSUE_ID = f"write_not_applied_{ZONE_ID}"
LOGGER = "custom_components.comfort_optimizer.actuator"

RANGE = (
    ClimateEntityFeature.TARGET_TEMPERATURE
    | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
    | ClimateEntityFeature.FAN_MODE
)
SINGLE = ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.FAN_MODE


def zone_cfg(**changes: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        CONF_CLIMATE: CLIMATE,
        CONF_MIN_GAP: 2.0,
        CONF_WRITE_MIN_CHANGE: 1.0,
        CONF_WRITE_MIN_INTERVAL_MIN: 30,
    }
    cfg.update(changes)
    return cfg


def heat_cool(low: float, high: float) -> dict[str, Any]:
    """set_temperature data for heat_cool."""
    return {"hvac_mode": "heat_cool", "target_temp_low": low, "target_temp_high": high}


def warnings_from(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.name == LOGGER and r.levelno >= logging.WARNING
    ]


def issue(hass: HomeAssistant) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, ISSUE_ID)


class FakeDevice:
    """An entity's state plus service handlers that record every call.

    Like a real entity, a handled call updates the state in the call's own
    context, unless `apply` is False. `fail` counts the calls still to raise
    HomeAssistantError.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entity_id: str,
        state: str,
        attrs: dict[str, Any],
        services: tuple[str, ...],
    ) -> None:
        self.hass = hass
        self.entity_id = entity_id
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.contexts: list[Context] = []
        self.fail = 0
        self.apply = True
        hass.states.async_set(entity_id, state, attrs)
        domain = entity_id.split(".")[0]
        for service in services:
            hass.services.async_register(domain, service, self._handle)

    async def _handle(self, call: ServiceCall) -> None:
        assert call.data["entity_id"] == self.entity_id
        self.calls.append((call.service, {k: v for k, v in call.data.items() if k != "entity_id"}))
        self.contexts.append(call.context)
        if self.fail:
            self.fail -= 1
            raise HomeAssistantError("test failure")
        if not self.apply:
            return
        current = self.hass.states.get(self.entity_id)
        assert current is not None
        state, attrs = self.update(
            call.service, dict(call.data), current.state, dict(current.attributes)
        )
        self.hass.states.async_set(self.entity_id, state, attrs, context=call.context)

    def update(
        self, service: str, data: dict[str, Any], state: str, attrs: dict[str, Any]
    ) -> tuple[str, dict[str, Any]]:
        raise NotImplementedError

    def set(self, state: str | None = None, context: Context | None = None, **attrs: Any) -> State:
        """Change the state as the user or a poll would (a new context by default)."""
        current = self.hass.states.get(self.entity_id)
        assert current is not None
        self.hass.states.async_set(
            self.entity_id,
            state if state is not None else current.state,
            {**current.attributes, **attrs},
            context=context or Context(),
        )
        new = self.hass.states.get(self.entity_id)
        assert new is not None
        return new

    @property
    def state(self) -> State:
        state = self.hass.states.get(self.entity_id)
        assert state is not None
        return state


# Climate attributes HA shows at the entity's display precision.
DISPLAYED = ("temperature", "target_temp_low", "target_temp_high", "min_temp", "max_temp")


class FakeClimate(FakeDevice):
    """climate.test. With `precision`, what it shows is rounded to it, as
    ClimateEntity's display_temp does (the device keeps the written value)."""

    def __init__(
        self,
        hass: HomeAssistant,
        state: str = "heat_cool",
        precision: float | None = None,
        **attrs: Any,
    ) -> None:
        self.precision = precision
        base: dict[str, Any] = {
            "hvac_modes": ["off", "heat", "cool", "heat_cool"],
            "min_temp": 50,
            "max_temp": 90,
            "supported_features": RANGE,
            "target_temp_low": 68,
            "target_temp_high": 76,
            "fan_modes": ["auto", "on"],
            "fan_mode": "auto",
        }
        super().__init__(
            hass,
            CLIMATE,
            state,
            self.shown({**base, **attrs}),
            ("set_temperature", "set_hvac_mode", "set_fan_mode"),
        )

    def shown(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if self.precision is None:
            return attrs
        return {
            key: round(value / self.precision) * self.precision
            if key in DISPLAYED and isinstance(value, (int, float))
            else value
            for key, value in attrs.items()
        }

    def update(self, service, data, state, attrs):
        if "hvac_mode" in data:
            state = data["hvac_mode"]
        for key in ("temperature", "target_temp_low", "target_temp_high", "fan_mode"):
            if key in data:
                attrs[key] = data[key]
        return state, self.shown(attrs)


def actuator(hass: HomeAssistant, unit: str = UNIT_F, **cfg: Any) -> ClimateActuator:
    return ClimateActuator(hass, zone_cfg(**cfg), unit, zone_id=ZONE_ID, zone_name=ZONE_NAME)


@pytest.fixture(autouse=True)
def us_units(hass: HomeAssistant) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM


# --- ClimateCaps ---


async def test_caps_from_state(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, target_temp_step=1)

    caps = ClimateCaps.from_state(fake.state, zone_cfg(), UNIT_F, UNIT_F)

    assert caps.supports_range is True
    assert caps.modes == ("off", "heat", "cool", "heat_cool")
    # The shown 50-90 shrunk by half a step and rounded inward: 51-89.
    assert (caps.min_temp, caps.max_temp, caps.min_gap, caps.step) == (51, 89, 2.0, 1)
    assert caps.fan_modes == ("auto", "on")


async def test_caps_default_min_gap_and_conversion(hass: HomeAssistant) -> None:
    hass.config.units = METRIC_SYSTEM
    fake = FakeClimate(hass, min_temp=7, max_temp=35, target_temp_step=0.5)

    caps = ClimateCaps.from_state(fake.state, zone_cfg(min_gap=None), UNIT_F, UNIT_C)

    # 7.5-34.5 C (7-35 shrunk inward onto the 0.5 C step), in the home unit
    # (F); the default gap is 2 F.
    assert caps.min_temp == pytest.approx(45.5)
    assert caps.max_temp == pytest.approx(94.1)
    assert caps.step == pytest.approx(0.9)
    assert caps.min_gap == 2.0

    # A C home: the default gap is 2 F scaled to C.
    caps = ClimateCaps.from_state(fake.state, zone_cfg(min_gap=None), UNIT_C, UNIT_C)
    assert caps.min_gap == pytest.approx(1.1)
    # No target_temp_step: HA's default display precision, 0.1 C (and 1 F).
    fake.set(target_temp_step=None)
    assert ClimateCaps.from_state(fake.state, zone_cfg(), UNIT_C, UNIT_C).step == 0.1
    hass.config.units = US_CUSTOMARY_SYSTEM
    caps = ClimateCaps.from_state(FakeClimate(hass).state, zone_cfg(), UNIT_F, UNIT_F)
    assert caps.step == 1


# --- apply ---


async def test_first_write_heat_cool(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 75) is True

    assert fake.calls == [
        ("set_temperature", heat_cool(70, 75)),
    ]
    assert act.last_written == Setpoints("heat_cool", 70, 75)
    # A fresh context per call.
    assert fake.state.context is fake.contexts[0]


async def test_change_under_threshold_is_skipped(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    freezer.tick(timedelta(minutes=31))

    assert await act.apply("heat_cool", 70.5, 75.5) is False
    assert len(fake.calls) == 1
    assert act.last_written == Setpoints("heat_cool", 70, 75)

    # A change of exactly the threshold is written.
    assert await act.apply("heat_cool", 71, 75) is True
    assert len(fake.calls) == 2


async def test_second_write_within_interval_skipped_unless_urgent(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    freezer.tick(timedelta(minutes=29))

    assert await act.apply("heat_cool", 72, 77) is False
    # A mode change meets the change threshold but still waits for the interval.
    assert await act.apply("cool", 72, 77) is False
    assert len(fake.calls) == 1

    assert await act.apply("heat_cool", 72, 77, urgent=True) is True
    assert len(fake.calls) == 2

    freezer.tick(timedelta(minutes=30))
    assert await act.apply("cool", 72, 77) is True
    assert fake.calls[-1] == ("set_temperature", {"hvac_mode": "cool", "temperature": 77})


async def test_protecting_write_skips_only_the_interval(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    freezer.tick(timedelta(minutes=5))

    # Unchanged, or changed by less than write_min_change: still skipped.
    assert await act.apply("heat_cool", 70, 75, protect=True) is False
    assert await act.apply("heat_cool", 70.5, 75.5, protect=True) is False
    assert len(fake.calls) == 1

    # A changed band is written within the interval.
    assert await act.apply("heat_cool", 69, 74, protect=True) is True
    assert fake.calls[-1] == ("set_temperature", heat_cool(69, 74))

    # A mode change counts as a change.
    freezer.tick(timedelta(minutes=5))
    assert await act.apply("cool", 69, 74, protect=True) is True
    assert fake.calls[-1] == ("set_temperature", {"hvac_mode": "cool", "temperature": 74})

    # Without protect the interval still holds.
    freezer.tick(timedelta(minutes=5))
    assert await act.apply("cool", 69, 72) is False
    assert len(fake.calls) == 3


async def test_skip_rule_defaults(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    # Not set: 1 F (scaled to the unit) and 30 minutes.
    act = actuator(hass, write_min_change=None, write_min_interval_min=None)
    await act.apply("heat_cool", 70, 75)

    freezer.tick(timedelta(minutes=29))
    assert await act.apply("heat_cool", 71, 75) is False
    freezer.tick(timedelta(minutes=1))
    assert await act.apply("heat_cool", 70.5, 75) is False
    assert await act.apply("heat_cool", 71, 75) is True
    assert len(fake.calls) == 2


@pytest.mark.parametrize(
    ("attrs", "low", "high", "expected"),
    [
        # Widened about the midpoint, ends rounded outward onto the step
        # (the default 1 F, or the entity's 0.5 F).
        ({}, 74, 75, (73, 76)),
        ({"target_temp_step": 0.5}, 74, 74.5, (72.5, 76)),
        # Past the entity's max (76 shown: 75 usable) after widening: the
        # band shifts inside.
        ({"max_temp": 76}, 74, 75, (72, 75)),
        # Past the min (73 shown: 74 usable): shifts up.
        ({"min_temp": 73}, 74, 75, (74, 77)),
    ],
)
async def test_gap_is_kept(
    hass: HomeAssistant,
    attrs: dict[str, Any],
    low: float,
    high: float,
    expected: tuple[float, float],
) -> None:
    fake = FakeClimate(hass, **attrs)
    act = actuator(hass, min_gap=3)

    assert await act.apply("heat_cool", low, high) is True

    data = fake.calls[0][1]
    assert (data["target_temp_low"], data["target_temp_high"]) == expected
    assert data["target_temp_high"] - data["target_temp_low"] >= 3
    assert act.last_written == Setpoints("heat_cool", *expected)


async def test_caps_narrower_than_gap_write_the_caps(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeClimate(hass, min_temp=74, max_temp=75)
    act = actuator(hass, min_gap=3)

    assert await act.apply("heat_cool", 74, 75) is True
    assert await act.apply("heat_cool", 74, 75, urgent=True) is True

    assert fake.calls[0][1] == heat_cool(74, 75)
    (warning,) = warnings_from(caplog)
    assert ZONE_NAME in warning
    assert warning.isascii()


async def test_clamps_to_entity_max(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, max_temp=76)
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 78) is True

    # The shown max may be rounded outward from the native one, so the
    # usable max is half a step inside, on the grid: 75.
    assert fake.calls[0][1]["target_temp_high"] == 75
    assert fake.calls[0][1]["target_temp_low"] == 70


async def test_cap_shown_rounded_outward(hass: HomeAssistant) -> None:
    # A C-native thermostat: max 32 C (89.6 F), shown as 90 F on a
    # whole-degree US display, with no target_temp_step.
    fake = FakeClimate(hass, precision=1, max_temp=89.6)
    assert fake.state.attributes["max_temp"] == 90
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 95) is True

    high = fake.calls[0][1]["target_temp_high"]
    assert high <= 89.6
    assert high == 89


async def test_fine_step_cap_on_a_whole_degree_display(hass: HomeAssistant) -> None:
    # A C-native thermostat with a 0.1 step: native max 89.6 F shown as 90
    # on a whole-degree display. Half a 0.1 step inward is not enough.
    fake = FakeClimate(hass, precision=1, max_temp=89.6, target_temp_step=0.1)
    assert fake.state.attributes["max_temp"] == 90
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 95) is True

    assert fake.calls[0][1]["target_temp_high"] <= 89.6


@pytest.mark.parametrize(
    ("step", "low", "high", "expected"),
    [
        (1, 70.4, 75.6, (70, 76)),
        # No step: whole degrees F, HA's default display precision.
        (None, 70.2, 75.6, (70, 76)),
        (0.5, 70.2, 75.3, (70, 75.5)),
        (0.1, 70.04, 75.36, (70, 75.4)),
    ],
)
async def test_target_temp_step_rounding(
    hass: HomeAssistant,
    step: float | None,
    low: float,
    high: float,
    expected: tuple[float, float],
) -> None:
    fake = FakeClimate(hass, target_temp_step=step)
    act = actuator(hass)

    await act.apply("heat_cool", low, high)

    data = fake.calls[0][1]
    assert (data["target_temp_low"], data["target_temp_high"]) == expected


async def test_f_home_on_a_metric_system(hass: HomeAssistant) -> None:
    hass.config.units = METRIC_SYSTEM
    fake = FakeClimate(
        hass, min_temp=7, max_temp=35, target_temp_low=20, target_temp_high=24, target_temp_step=0.5
    )
    act = actuator(hass, UNIT_F)

    # 72 F = 22.2 C and 76 F = 24.4 C, rounded to the entity's 0.5 C step.
    assert await act.apply("heat_cool", 72, 76) is True

    assert fake.calls[0][1] == heat_cool(22.0, 24.5)
    written = act.last_written
    assert written is not None
    assert (written.low, written.high) == (pytest.approx(71.6), pytest.approx(76.1))
    # The device shows what was written: verified, in either unit.
    assert await act.verify() is True
    assert act.is_manual_change(fake.set(target_temp_high=25)) is True


async def test_c_home_on_a_us_system(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass, UNIT_C, min_gap=1.1, write_min_change=0.5)

    # 21 C = 69.8 F and 24 C = 75.2 F, rounded to the default 1 F step.
    await act.apply("heat_cool", 21, 24)

    assert fake.calls[0][1] == heat_cool(70.0, 75.0)


async def test_single_setpoint(hass: HomeAssistant) -> None:
    fake = FakeClimate(
        hass,
        "cool",
        supported_features=SINGLE,
        hvac_modes=["off", "heat", "cool"],
        target_temp_step=0.5,
    )
    act = actuator(hass, min_gap=3)

    # cool writes high, heat writes low; there is no gap to keep.
    assert await act.apply("cool", 74, 74.5) is True
    assert await act.apply("heat", 70, 74.5, urgent=True) is True

    assert fake.calls == [
        ("set_temperature", {"hvac_mode": "cool", "temperature": 74.5}),
        ("set_temperature", {"hvac_mode": "heat", "temperature": 70}),
    ]
    assert act.last_written == Setpoints("heat", 70, None)


async def test_off_sets_only_the_mode(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)

    assert await act.apply("off", 70, 75) is True

    assert fake.calls == [("set_hvac_mode", {"hvac_mode": "off"})]
    assert act.last_written == Setpoints("off", None, None)


@pytest.mark.parametrize(
    ("attrs", "mode"),
    [
        ({"hvac_modes": ["off", "cool"]}, "heat"),
        ({"hvac_modes": ["off", "cool"]}, "heat_cool"),
        # heat_cool needs a range thermostat.
        ({"supported_features": SINGLE}, "heat_cool"),
    ],
)
async def test_mode_not_supported(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture, attrs: dict[str, Any], mode: str
) -> None:
    fake = FakeClimate(hass, "cool", **attrs)
    act = actuator(hass)

    assert await act.apply(mode, 70, 75) is False
    assert await act.apply(mode, 70, 75, urgent=True) is False

    assert fake.calls == []
    (warning,) = warnings_from(caplog)
    assert mode in warning


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
async def test_unavailable_climate_makes_no_call(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture, state: str | None
) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("cool", 70, 75)
    if state is None:
        hass.states.async_remove(CLIMATE)
    else:
        fake.set(state)
    fake.calls.clear()

    assert await act.apply("heat_cool", 70, 75, urgent=True) is False
    assert await act.verify() is False
    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is False
    assert await act.pause_for_windows() is None
    await act.resume_after_windows("cool")
    await act.ensure_fan_not_always_on()
    if state is not None:
        assert act.is_manual_change(fake.state) is False

    assert fake.calls == []
    assert issue(hass) is None


async def test_pause_while_unavailable_stores_nothing(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, "unavailable")
    act = actuator(hass)

    assert await act.pause_for_windows() is None
    assert fake.calls == []


async def test_apply_safe_is_an_urgent_safe_band(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    freezer.tick(timedelta(minutes=1))

    # Limits 68-78 shrunk by 1.5 F at each end, written despite the interval.
    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is True

    assert fake.calls[-1] == (
        "set_temperature",
        heat_cool(69.5, 76.5),
    )


async def test_apply_safe_does_not_turn_on_a_device_someone_turned_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    fake.set(target_temp_low=70)
    assert await act.verify() is True
    fake.set("off")  # by hand: our last write was not "off"
    freezer.tick(timedelta(minutes=1))
    calls = len(fake.calls)

    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is False

    assert len(fake.calls) == calls


async def test_apply_safe_does_not_turn_on_a_device_that_was_never_written(
    hass: HomeAssistant,
) -> None:
    fake = FakeClimate(hass, "off")
    act = actuator(hass)

    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is False

    assert fake.calls == []


async def test_apply_safe_still_writes_after_our_own_off(hass: HomeAssistant) -> None:
    """The windows pause turns the HVAC off itself: the safe band may bring it back."""
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    assert await act.pause_for_windows() == "heat_cool"
    assert fake.state.state == "off"

    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is True

    assert fake.calls[-1][1]["hvac_mode"] == "heat_cool"


# --- failures, verify and the repair issue ---


async def test_one_failure_is_retried(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    fake.fail = 1
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 75) is True

    assert len(fake.calls) == 2
    # The retry has its own context.
    assert fake.contexts[0] is not fake.contexts[1]
    assert issue(hass) is None
    assert await act.verify() is True


async def test_two_failures_raise_the_issue_and_lock_the_cycle(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    fake.fail = 2
    act = actuator(hass)

    assert await act.apply("heat_cool", 70, 75) is False

    assert len(fake.calls) == 2
    entry = issue(hass)
    assert entry is not None
    assert entry.translation_key == "write_not_applied"
    assert entry.translation_placeholders == {"zone": ZONE_NAME}
    assert entry.severity == ir.IssueSeverity.WARNING
    assert entry.is_fixable is False
    assert act.last_written is None

    # No further climate calls in this cycle.
    assert await act.apply("heat_cool", 70, 75, urgent=True) is False
    assert await act.apply_safe(ComfortLimits(68, 78, 50), 75) is False
    assert await act.verify() is False
    await act.ensure_fan_not_always_on()
    assert len(fake.calls) == 2

    # The next cycle writes again; a verified write removes the issue.
    act.new_cycle()
    assert await act.apply("heat_cool", 70, 75) is True
    assert len(fake.calls) == 3
    assert issue(hass) is not None
    assert await act.verify() is True
    assert issue(hass) is None


async def test_verify_within_tolerance(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)

    # The device shows 70.2: within half the default 1 F step.
    fake.set(target_temp_low=70.2)

    assert await act.verify() is True
    assert len(fake.calls) == 1
    # Nothing left to verify.
    assert await act.verify() is True
    assert len(fake.calls) == 1


async def test_verify_mismatch_retries_then_raises_the_issue(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    fake.apply = False
    # Beyond half the 1 F step.
    fake.set(target_temp_low=71)

    # Beyond tolerance: one urgent retry of the same write.
    assert await act.verify() is True
    assert fake.calls == [fake.calls[0]] * 2
    assert issue(hass) is None

    # Still not applied on the next cycle: the issue, no further retry.
    act.new_cycle()
    assert await act.verify() is False
    assert len(fake.calls) == 2
    assert issue(hass) is not None
    # Given up on: manual changes are seen again.
    assert act.is_manual_change(fake.set(target_temp_low=72)) is True
    # Later cycles: still False, no retry, no further warning.
    act.new_cycle()
    assert await act.verify() is False
    assert len(fake.calls) == 2
    assert len([w for w in warnings_from(caplog) if "still does not show" in w]) == 1

    # Applied at last: the issue goes.
    fake.set(target_temp_low=70)
    act.new_cycle()
    assert await act.verify() is True
    assert issue(hass) is None
    assert len(fake.calls) == 2


async def test_verify_keeps_the_issue_after_a_failed_later_write(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    assert await act.verify() is True
    freezer.tick(timedelta(minutes=31))
    fake.fail = 2
    assert await act.apply("heat_cool", 72, 77) is False
    assert issue(hass) is not None

    # The state still shows the last write, but the newer one failed: the issue stays.
    act.new_cycle()
    assert await act.verify() is False
    assert issue(hass) is not None

    # The failed write goes through and is verified: the issue goes.
    assert await act.apply("heat_cool", 72, 77) is True
    assert await act.verify() is True
    assert issue(hass) is None


async def test_write_after_a_failure_is_not_skipped(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass, target_temp_step=0.5)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    assert await act.verify() is True
    freezer.tick(timedelta(minutes=31))
    fake.fail = 2
    assert await act.apply("heat_cool", 72, 77) is False

    # The next target is within write_min_change of the last successful
    # write, so it would normally be skipped: sent anyway after the failure.
    act.new_cycle()
    assert await act.apply("heat_cool", 70.5, 75) is True
    assert fake.calls[-1] == ("set_temperature", heat_cool(70.5, 75))
    assert issue(hass) is not None
    assert await act.verify() is True
    assert issue(hass) is None

    # Back to normal: a small change is skipped again.
    freezer.tick(timedelta(minutes=31))
    assert await act.apply("heat_cool", 71, 75) is False


async def test_successful_fan_mode_call_clears_a_failed_one(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    assert await act.verify() is True
    fake.set(fan_mode="on")
    fake.fail = 2
    await act.ensure_fan_not_always_on()
    assert issue(hass) is not None

    # The fan mode is set on the next cycle; the setpoints still show the
    # last write, so the issue goes.
    act.new_cycle()
    await act.ensure_fan_not_always_on()
    assert fake.state.attributes["fan_mode"] == "auto"
    assert await act.verify() is True
    assert issue(hass) is None


async def test_whole_degree_display_without_a_step(hass: HomeAssistant) -> None:
    # No target_temp_step and HA's default display precision (whole F).
    fake = FakeClimate(hass, precision=1)
    act = actuator(hass)

    assert await act.apply("heat_cool", 70.5, 75) is True

    # Written on the whole-degree grid, so the display shows exactly that.
    assert fake.calls[0][1] == heat_cool(71, 75)
    shown = fake.state.attributes
    assert (shown["target_temp_low"], shown["target_temp_high"]) == (71, 75)
    assert await act.verify() is True
    assert len(fake.calls) == 1
    assert issue(hass) is None


async def test_caps_are_rounded_inward_onto_the_step(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, min_temp=50.4, max_temp=89.6, target_temp_step=1)
    act = actuator(hass)

    caps = ClimateCaps.from_state(fake.state, zone_cfg(), UNIT_F, UNIT_F)
    assert (caps.min_temp, caps.max_temp) == (51, 89)

    # Clamped values stay inside the native range.
    assert await act.apply("heat_cool", 40, 95) is True
    assert fake.calls[0][1] == heat_cool(51, 89)


async def test_verify_mode_mismatch(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    fake.set("cool")

    assert await act.verify() is True
    assert len(fake.calls) == 2
    assert fake.state.state == "heat_cool"


async def test_verify_retry_failing_twice_raises_the_issue(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)
    fake.set(target_temp_low=72)
    fake.fail = 2

    assert await act.verify() is False

    assert len(fake.calls) == 3
    assert issue(hass) is not None


async def test_verify_without_a_write(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)

    assert await act.verify() is True
    assert fake.calls == []


# --- manual changes ---


async def test_manual_change_detected_our_own_write_not(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    # Nothing written yet.
    assert act.is_manual_change(fake.set(target_temp_low=65)) is False

    await act.apply("heat_cool", 70, 75)
    ours = fake.state
    assert act.is_manual_change(ours) is False
    # Before verify, a poll that still shows the old values is not manual.
    assert act.is_manual_change(fake.set(target_temp_low=65)) is False
    fake.set(target_temp_low=70)
    assert await act.verify() is True

    # A poll with the written values, in a new context: not manual.
    assert act.is_manual_change(fake.set(target_temp_low=70)) is False
    # The user's change: manual.
    assert act.is_manual_change(fake.set(target_temp_low=72)) is True
    assert act.is_manual_change(fake.set("cool", target_temp_low=70)) is True
    # A change within tolerance is not.
    assert act.is_manual_change(fake.set("heat_cool", target_temp_low=70.2)) is False
    # A state in our context, or a child of it, is ours whatever it shows.
    changed = {**ours.attributes, "target_temp_low": 60}
    assert act.is_manual_change(State(CLIMATE, "heat_cool", changed, context=ours.context)) is False
    child = Context(parent_id=ours.context.id)
    assert act.is_manual_change(State(CLIMATE, "heat_cool", changed, context=child)) is False
    assert act.is_manual_change(State(CLIMATE, "unavailable", {}, context=Context())) is False


# --- windows ---


async def test_windows_pause_and_resume(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, "cool", temperature=75)
    act = actuator(hass)

    assert await act.pause_for_windows() == "cool"
    assert fake.calls == [("set_hvac_mode", {"hvac_mode": "off"})]
    assert fake.state.state == "off"
    assert act.last_written == Setpoints("off", None, None)
    # Our own write, and once verified, still not manual.
    assert act.is_manual_change(fake.state) is False
    assert await act.verify() is True
    assert act.is_manual_change(fake.set(context=Context())) is False

    await act.resume_after_windows("cool")
    assert fake.calls[-1] == ("set_hvac_mode", {"hvac_mode": "cool"})
    assert fake.state.state == "cool"
    assert act.last_written == Setpoints("cool", None, None)

    # The next apply sets the temperatures, despite the interval.
    assert await act.apply("cool", 70, 76) is True
    assert fake.calls[-1] == ("set_temperature", {"hvac_mode": "cool", "temperature": 76})


async def test_windows_pause_when_already_off(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, "off")
    act = actuator(hass)

    assert await act.pause_for_windows() == "off"
    assert fake.calls == []


async def test_windows_pause_again_returns_the_paused_mode(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, "cool", temperature=75)
    act = actuator(hass)

    assert await act.pause_for_windows() == "cool"
    # Paused again before any resume: already off, so no call, and the
    # earlier mode (not "off") is what to resume.
    assert await act.pause_for_windows() == "cool"
    assert fake.calls == [("set_hvac_mode", {"hvac_mode": "off"})]

    await act.resume_after_windows("cool")
    # Resumed: a pause while off returns "off" again.
    fake.set("off")
    assert await act.pause_for_windows() == "off"
    assert fake.calls == [
        ("set_hvac_mode", {"hvac_mode": "off"}),
        ("set_hvac_mode", {"hvac_mode": "cool"}),
    ]


async def test_windows_pause_without_an_off_mode(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeClimate(hass, "cool", hvac_modes=["heat", "cool"])
    act = actuator(hass)

    # Never turned off: nothing to resume, and the next pause tries again.
    assert await act.pause_for_windows() is None
    assert await act.pause_for_windows() is None

    assert fake.calls == []
    (warning,) = warnings_from(caplog)
    assert "off" in warning


async def test_windows_pause_while_unavailable_returns_nothing(
    hass: HomeAssistant,
) -> None:
    fake = FakeClimate(hass, "heat_cool")
    act = actuator(hass)
    assert await act.pause_for_windows() == "heat_cool"
    fake.set("unavailable")
    fake.calls.clear()

    assert await act.pause_for_windows() is None
    assert fake.calls == []


async def test_windows_pause_that_fails_stores_nothing_and_retries(
    hass: HomeAssistant,
) -> None:
    fake = FakeClimate(hass, "cool", temperature=75)
    act = actuator(hass)
    fake.fail = 2

    assert await act.pause_for_windows() is None
    assert issue(hass) is not None
    assert fake.state.state == "cool"
    assert await act.pause_for_windows() is None  # locked for the rest of the cycle

    act.new_cycle()
    assert await act.pause_for_windows() == "cool"
    assert fake.state.state == "off"
    # Already off now: the mode stored by the successful pause.
    assert await act.pause_for_windows() == "cool"


# --- fan mode ---


@pytest.mark.parametrize(
    ("fan_modes", "fan_mode", "expected"),
    [
        (["auto", "on"], "on", "auto"),
        (["Auto", "Always On"], "Always On", "Auto"),
        (["always_on", "auto_low", "schedule"], "always_on", "schedule"),
        (["On", "AUTO_LOW"], "On", "AUTO_LOW"),
        (["always", "auto"], "always", "auto"),
        # Not always on: no call.
        (["auto", "on"], "auto", None),
        (["low", "medium", "diffuse"], "diffuse", None),
        (["only", "auto"], "only", None),
    ],
)
async def test_fan_always_on_is_reset(
    hass: HomeAssistant, fan_modes: list[str], fan_mode: str, expected: str | None
) -> None:
    fake = FakeClimate(hass, fan_modes=fan_modes, fan_mode=fan_mode)
    act = actuator(hass)

    await act.ensure_fan_not_always_on()

    if expected is None:
        assert fake.calls == []
    else:
        assert fake.calls == [("set_fan_mode", {"fan_mode": expected})]
        assert act.is_manual_change(fake.state) is False


async def test_fan_always_on_without_a_replacement(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeClimate(hass, fan_modes=["on", "circulate"], fan_mode="on")
    act = actuator(hass)

    await act.ensure_fan_not_always_on()
    await act.ensure_fan_not_always_on()

    assert fake.calls == []
    (warning,) = warnings_from(caplog)
    assert ZONE_NAME in warning


# --- FanActuator ---


class FakeSelect(FakeDevice):
    def __init__(self, hass: HomeAssistant, option: str, options: list[str]) -> None:
        super().__init__(hass, SELECT, option, {"options": options}, ("select_option",))

    def update(self, service, data, state, attrs):
        return data["option"], attrs


class FakeFan(FakeDevice):
    """fan.test. With `step`, a set percentage goes up to the next step."""

    def __init__(
        self, hass: HomeAssistant, state: str, percentage: int | None, step: int | None = None
    ) -> None:
        self.step = step
        attrs: dict[str, Any] = {"percentage": percentage}
        if step is not None:
            attrs["percentage_step"] = step
        super().__init__(hass, FAN, state, attrs, ("set_percentage", "turn_on", "turn_off"))

    def update(self, service, data, state, attrs):
        if service == "turn_off":
            return "off", {**attrs, "percentage": 0}
        if service == "set_percentage":
            percentage = data["percentage"]
            if self.step is not None:
                percentage = math.ceil(percentage / self.step) * self.step
            return "on", {**attrs, "percentage": percentage}
        return "on", attrs


async def test_select_low_and_restore(hass: HomeAssistant) -> None:
    fake = FakeSelect(hass, "High", ["Off", "Low", "Medium", "High"])
    fan = FanActuator(hass, SELECT)

    # Nothing remembered: no restore call.
    await fan.set_low(False)
    await fan.set_low(True)
    await fan.set_low(True)
    await fan.set_low(False)
    await fan.set_low(False)

    assert fake.calls == [
        ("select_option", {"option": "Low"}),
        ("select_option", {"option": "High"}),
    ]


async def test_select_prefers_the_exact_low_option(hass: HomeAssistant) -> None:
    fake = FakeSelect(hass, "high", ["very low", "LOW", "high"])
    fan = FanActuator(hass, SELECT)

    await fan.set_low(True)

    assert fake.calls == [("select_option", {"option": "LOW"})]


async def test_select_without_a_low_option(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    fake = FakeSelect(hass, "high", ["off", "high"])
    fan = FanActuator(hass, SELECT)

    await fan.set_low(True)
    await fan.set_low(False)

    assert fake.calls == []
    (warning,) = warnings_from(caplog)
    assert SELECT in warning


async def test_fan_low_and_restore(hass: HomeAssistant) -> None:
    fake = FakeFan(hass, "on", 66)
    fan = FanActuator(hass, FAN)

    await fan.set_low(True)
    await fan.set_low(True)
    await fan.set_low(False)
    await fan.set_low(False)

    assert fake.calls == [
        ("set_percentage", {"percentage": 33}),
        ("set_percentage", {"percentage": 66}),
    ]


async def test_stepped_fan_low_is_not_rewritten(hass: HomeAssistant) -> None:
    fake = FakeFan(hass, "on", 100, step=25)
    fan = FanActuator(hass, FAN)

    await fan.set_low(True)
    # The fan shows 50 (its step at or above 33): already low.
    assert fake.state.attributes["percentage"] == 50
    await fan.set_low(True)
    await fan.set_low(False)

    assert fake.calls == [
        ("set_percentage", {"percentage": 33}),
        ("set_percentage", {"percentage": 100}),
    ]


async def test_failed_restore_is_retried(hass: HomeAssistant) -> None:
    select = FakeSelect(hass, "High", ["Low", "High"])
    fan = FakeFan(hass, "on", 66)
    select_fan = FanActuator(hass, SELECT)
    fan_fan = FanActuator(hass, FAN)
    await select_fan.set_low(True)
    await fan_fan.set_low(True)
    select.fail = fan.fail = 1

    # The restore fails, so it is still remembered and tried again.
    await select_fan.set_low(False)
    await fan_fan.set_low(False)
    await select_fan.set_low(False)
    await fan_fan.set_low(False)
    await select_fan.set_low(False)
    await fan_fan.set_low(False)

    assert select.calls == [("select_option", {"option": "Low"})] + [
        ("select_option", {"option": "High"})
    ] * 2
    assert fan.calls == [("set_percentage", {"percentage": 33})] + [
        ("set_percentage", {"percentage": 66})
    ] * 2
    assert (select.state.state, fan.state.attributes["percentage"]) == ("High", 66)


async def test_fan_low_from_off_restores_off(hass: HomeAssistant) -> None:
    fake = FakeFan(hass, "off", 0)
    fan = FanActuator(hass, FAN)

    await fan.set_low(True)
    await fan.set_low(False)

    assert fake.calls == [("set_percentage", {"percentage": 33}), ("turn_off", {})]
    assert fake.state.state == "off"


@pytest.mark.parametrize("entity_id", [SELECT, FAN])
async def test_unavailable_fan_makes_no_call(hass: HomeAssistant, entity_id: str) -> None:
    fake: FakeDevice
    if entity_id == SELECT:
        fake = FakeSelect(hass, "High", ["Low", "High"])
    else:
        fake = FakeFan(hass, "on", 66)
    fan = FanActuator(hass, entity_id)
    await fan.set_low(True)
    fake.set("unavailable")
    fake.calls.clear()

    await fan.set_low(False)
    await fan.set_low(True)

    assert fake.calls == []


# --- DehumidifierActuator ---


class FakeDehumidifier(FakeDevice):
    def __init__(self, hass: HomeAssistant, state: str, **attrs: Any) -> None:
        super().__init__(
            hass, DEHUM, state, attrs, ("set_humidity", "turn_on", "turn_off")
        )

    def update(self, service, data, state, attrs):
        if service == "set_humidity":
            return state, {**attrs, "humidity": data["humidity"]}
        return ("on" if service == "turn_on" else "off"), attrs


async def test_dehumidifier_with_target_humidity(hass: HomeAssistant) -> None:
    fake = FakeDehumidifier(hass, "off", humidity=55, min_humidity=35, max_humidity=80)
    dehum = DehumidifierActuator(hass, DEHUM)

    await dehum.set(True, 50.4)
    # Unchanged: no call.
    await dehum.set(True, 50)
    await dehum.set(False, 50)
    await dehum.set(False, 50)
    # Clamped into the entity's range.
    await dehum.set(True, 20)

    assert fake.calls == [
        ("set_humidity", {"humidity": 50}),
        ("turn_on", {}),
        ("turn_off", {}),
        ("set_humidity", {"humidity": 35}),
        ("turn_on", {}),
    ]


async def test_dehumidifier_without_target_humidity(hass: HomeAssistant) -> None:
    fake = FakeDehumidifier(hass, "off")
    dehum = DehumidifierActuator(hass, DEHUM)

    await dehum.set(True, 50)
    await dehum.set(True, 45)
    await dehum.set(False, 50)
    await dehum.set(False, 50)

    assert fake.calls == [("turn_on", {}), ("turn_off", {})]


@pytest.mark.parametrize("goal", [math.nan, math.inf, None])
async def test_dehumidifier_goal_not_finite(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture, goal: float | None
) -> None:
    fake = FakeDehumidifier(hass, "on", humidity=55)
    dehum = DehumidifierActuator(hass, DEHUM)

    await dehum.set(True, goal)  # type: ignore[arg-type]
    await dehum.set(False, goal)  # type: ignore[arg-type]

    assert fake.calls == []
    (warning,) = warnings_from(caplog)
    assert DEHUM in warning


async def test_unavailable_dehumidifier_makes_no_call(hass: HomeAssistant) -> None:
    fake = FakeDehumidifier(hass, "unavailable", humidity=55)
    dehum = DehumidifierActuator(hass, DEHUM)

    await dehum.set(True, 50)
    await dehum.set(False, 50)

    assert fake.calls == []


# --- adopt_state ---


async def test_adopt_state_takes_the_device_as_the_baseline(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    assert await act.apply("heat_cool", 70, 75) is True
    assert await act.verify() is True  # not pending any more
    written_at = act.written_at
    fake.set("cool", temperature=73)  # changed while we were not in control
    fake.calls.clear()

    assert act.adopt_state() is True

    assert fake.calls == []
    assert act.last_written == Setpoints("cool", None, 73)
    assert act.written_at == written_at
    # Nothing pending: no retry, and later changes are judged against it.
    assert await act.verify() is True
    assert fake.calls == []
    assert act.is_manual_change(fake.set(current_temperature=74)) is False
    assert act.is_manual_change(fake.set(temperature=70)) is True
    assert act.is_manual_change(fake.set("off")) is True

    fake.set("heat_cool", target_temp_low=66, target_temp_high=77)
    assert act.adopt_state() is True
    assert act.last_written == Setpoints("heat_cool", 66, 77)
    fake.set("off")
    assert act.adopt_state() is True
    assert act.last_written == Setpoints("off", None, None)

    fake.set("unavailable")
    assert act.adopt_state() is False
    assert act.last_written == Setpoints("off", None, None)


async def test_adopt_state_keeps_a_pending_write(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass)
    fake.apply = False  # a cloud thermostat that has not shown the write yet
    act = actuator(hass)
    await act.pause_for_windows()
    written = act.last_written
    assert written == Setpoints("off", None, None)

    assert act.adopt_state() is False
    assert act.last_written == written
    # Still pending: the old values are not a hand change, and the write is
    # retried once, then given up on with the issue.
    assert act.is_manual_change(fake.set(current_temperature=74)) is False
    fake.calls.clear()
    assert await act.verify() is True
    assert fake.calls == [("set_hvac_mode", {"hvac_mode": "off"})]
    assert act.adopt_state() is False  # pending again after the retry
    assert await act.verify() is False
    assert issue(hass) is not None

    # Given up on: no longer pending, so the device can be adopted again.
    assert act.adopt_state() is True
    assert act.last_written == Setpoints("heat_cool", 68, 76)


# --- Task 19b fix round 1 ---


async def test_a_new_write_clears_the_paused_mode(hass: HomeAssistant) -> None:
    fake = FakeClimate(hass, "cool", temperature=75)
    act = actuator(hass)
    assert await act.pause_for_windows() == "cool"

    # The zone's own write supersedes the pause (no resume_after_windows).
    assert await act.apply("heat_cool", 70, 75) is True
    fake.set("off")  # turned off later, by someone else

    # The mode before this pause is "off", not the older paused "cool".
    assert await act.pause_for_windows() == "off"
    assert fake.calls[-1] == ("set_temperature", heat_cool(70, 75))


async def test_protect_write_while_pending_is_the_one_verified_and_retried(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    fake = FakeClimate(hass)
    act = actuator(hass)
    await act.apply("heat_cool", 70, 75)  # pending verify
    fake.apply = False  # the device ignores what comes next
    freezer.tick(timedelta(minutes=2))

    assert await act.apply("heat_cool", 68, 73, protect=True) is True
    assert act.last_written == Setpoints("heat_cool", 68, 73)

    # The device still shows 70-75: verify retries the new write once...
    assert await act.verify() is True
    assert fake.calls[-1] == ("set_temperature", heat_cool(68, 73))
    assert len(fake.calls) == 3
    # ...then gives up on it and raises the issue.
    assert await act.verify() is False
    assert len(fake.calls) == 3
    assert issue(hass) is not None

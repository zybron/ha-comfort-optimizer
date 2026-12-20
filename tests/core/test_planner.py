"""Tests for the cost-optimal HVAC planner."""

from __future__ import annotations

import dataclasses
import math
import random
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from custom_components.comfort_optimizer.core.comfort import (
    defaults_for_unit,
    limits_at,
)
from custom_components.comfort_optimizer.core.planner import (
    _COOL,
    _HEAT,
    _IDLE,
    _Solution,
    _actions,
    _band,
    _check_input,
    _model,
    MODE_COOL,
    MODE_HEAT,
    MODE_HEAT_COOL,
    _open_gap,
    plan_zone,
    safe_band,
)
from custom_components.comfort_optimizer.core.types import (
    ComfortLimits,
    Plan,
    PlanInput,
    PlanStep,
    ThermalParams,
)
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

# A fixed-offset "local" zone, so the tests never depend on the machine's zone.
LOCAL = timezone(timedelta(hours=-4))
NY = ZoneInfo("America/New_York")
STEP = timedelta(minutes=15)
NOON = datetime(2026, 7, 1, 12, 0, tzinfo=LOCAL)
AWAKE = ComfortLimits(70.0, 78.0, 55.0)
OFF_PEAK = 0.10
PEAK = 0.30
EPS = 1e-9


def _params(
    *,
    a: float = 0.02,
    g: float = 0.05,
    c_cool: float = -0.8,
    c_heat: float = 0.9,
    max_cool_kwh: float = 1.5,
    max_heat_kwh: float = 2.5,
    rmse: float | None = 0.3,
    low_confidence: bool = False,
) -> ThermalParams:
    """Synthetic fitted params (the Task 6 test model); margin 0.5 F by default."""
    return ThermalParams(
        a=a,
        g=g,
        c_cool=c_cool,
        c_heat=c_heat,
        max_cool_kwh=max_cool_kwh,
        max_heat_kwh=max_heat_kwh,
        rmse=rmse,
        n_samples=1000,
        low_confidence=low_confidence,
        fitted_at=datetime(2026, 7, 1, tzinfo=UTC),
    )


def _inp(n: int = 48, **kw) -> PlanInput:
    """A PlanInput for `n` steps from noon; any field can be overridden."""
    fields = {
        "start": NOON,
        "t_in": 74.0,
        "params": _params(),
        "t_out": [75.0] * n,
        "prices": [OFF_PEAK] * n,
        "limits": [AWAKE] * n,
        "unit": UNIT_F,
        "precondition_limit": 74.0,
        "supports_range": True,
        "min_gap": 2.0,
    }
    fields.update(kw)
    return PlanInput(**fields)


def _tou(
    start: datetime, n: int, peak_from: int = 18, peak_to: int = 21
) -> list[float]:
    """Off-peak prices, PEAK for steps starting in [peak_from, peak_to) local."""
    prices = []
    for k in range(n):
        hour = (start + k * STEP).hour
        prices.append(PEAK if peak_from <= hour < peak_to else OFF_PEAK)
    return prices


def _g(x: float, res: float = 0.5) -> float:
    """`x` rounded to the nearest grid point (halves up), as the band rounds."""
    return math.floor(x / res + 0.5) * res


def _states(plan: Plan) -> list[float]:
    return [s.t_pred for s in plan.steps]


# --- types --------------------------------------------------------------------


def test_types_are_frozen_with_the_documented_fields():
    assert [f.name for f in dataclasses.fields(PlanInput)] == [
        "start",
        "t_in",
        "params",
        "t_out",
        "prices",
        "limits",
        "unit",
        "precondition_limit",
        "supports_range",
        "min_gap",
        "step",
        "prev_mode",
        "mass",
    ]
    assert [f.name for f in dataclasses.fields(PlanStep)] == [
        "t",
        "low",
        "high",
        "t_pred",
        "price",
        "e_cool",
        "e_heat",
    ]
    assert [f.name for f in dataclasses.fields(Plan)] == [
        "steps",
        "low",
        "high",
        "hvac_mode",
        "reason",
        "cost",
        "feasible",
        "margin",
    ]
    inp = _inp()
    assert inp.step == STEP and inp.prev_mode is None
    with pytest.raises(dataclasses.FrozenInstanceError):
        inp.t_in = 1.0  # type: ignore[misc]


# --- the brief's tests ----------------------------------------------------------


def _scenario(rng: random.Random, unit: str, weather: str, pricing: str) -> PlanInput:
    """A random 24-hour plan input from 20:00, with the sleep window inside it.

    Built in F, then converted when `unit` is C (params scaled by 5/9).
    """
    n = 96
    start = datetime(2026, 7, 1, 20, 0, tzinfo=LOCAL)
    lo_out, hi_out = {"hot": (82, 100), "cold": (10, 45), "mild": (58, 80)}[weather]
    phase = rng.uniform(0, 2 * math.pi)
    t_out = [
        (lo_out + hi_out) / 2
        + (hi_out - lo_out) / 2 * math.sin(2 * math.pi * k / 96 + phase)
        + rng.gauss(0, 1.0)
        for k in range(n)
    ]
    if pricing == "flat":
        prices = [0.12] * n
    elif pricing == "tou":
        prices = _tou(start, n, peak_from=rng.choice([15, 16, 17]), peak_to=21)
    else:
        prices = [rng.choice([0.05, 0.1, 0.12, 0.2, 0.9, 2.5]) for _ in range(n)]
    narrow = rng.random() < 0.25
    awake_min, asleep_min, max_t = (72.0, 71.0, 74.5) if narrow else (70.0, 67.0, 78.0)
    limits = []
    for k in range(n):
        hour = (start + k * STEP).hour
        asleep = hour >= 23 or hour < 6
        limits.append((asleep_min if asleep else awake_min, max_t))
    params: ThermalParams | None = _params(
        rmse=rng.choice([None, 0.2, 0.5, 0.9]), low_confidence=rng.random() < 0.2
    )
    if weather == "mild" and rng.random() < 0.5:
        params = None  # the surrogate only has capacity for mild weather
    lo0, hi0 = limits[0]
    t_in = rng.uniform(lo0, hi0)
    pc = rng.uniform(72.0, 76.0)
    min_gap = rng.choice([0.0, 2.0, 3.0])
    if unit == UNIT_C:

        def c(x: float) -> float:
            return (x - 32) * 5 / 9

        t_out = [c(x) for x in t_out]
        limits = [(c(lo), c(hi)) for lo, hi in limits]
        t_in, pc, min_gap = c(t_in), c(pc), min_gap * 5 / 9
        if params is not None:
            k = 5 / 9
            params = dataclasses.replace(
                params,
                g=params.g * k,
                c_cool=params.c_cool * k,
                c_heat=params.c_heat * k,
                rmse=None if params.rmse is None else params.rmse * k,
            )
    return PlanInput(
        start=start,
        t_in=t_in,
        params=params,
        t_out=t_out,
        prices=prices,
        limits=[ComfortLimits(lo, hi, 55.0) for lo, hi in limits],
        unit=unit,
        precondition_limit=pc,
        supports_range=rng.random() < 0.7,
        min_gap=min_gap,
    )


def test_never_plans_outside_limits():
    rng = random.Random(20261202)
    plans = 0
    seen = set()
    for unit, name in ((UNIT_F, "F"), (UNIT_C, "C")):
        for weather in ("hot", "cold", "mild"):
            for pricing in ("flat", "tou", "spiky"):
                for _ in range(4):
                    inp = _scenario(rng, unit, weather, pricing)
                    plan = plan_zone(inp)
                    plans += 1
                    label = f"{name} {weather} {pricing}"
                    assert plan.feasible, label
                    assert plan.steps[0].t_pred == inp.t_in
                    for step, lim in zip(plan.steps, inp.limits, strict=True):
                        assert lim.min_temp - EPS <= step.t_pred, label
                        assert step.t_pred <= lim.max_temp + EPS, label
                    lim0 = inp.limits[0]
                    assert plan.low <= plan.high
                    if inp.supports_range and inp.min_gap > (
                        lim0.max_temp - lim0.min_temp
                    ):
                        # Limits narrower than min_gap: widened past them (C3).
                        assert plan.high - plan.low >= inp.min_gap - EPS, label
                    else:
                        assert lim0.min_temp - EPS <= plan.low, label
                        assert plan.high <= lim0.max_temp + EPS, label
                    if inp.supports_range:
                        assert plan.high - plan.low >= inp.min_gap - EPS, label
                    assert plan.reason.isascii()
                    seen.update(
                        ("cool" if s.e_cool else "heat" if s.e_heat else "idle")
                        for s in plan.steps
                    )
                    seen.add(plan.reason.split(" before ")[0].split(" until ")[0])
                    assert plan.cost == pytest.approx(
                        sum((s.e_cool + s.e_heat) * s.price for s in plan.steps)
                    )
                    _assert_no_dip(inp, plan, label)
    assert plans == 72
    # The sweep exercises every action kind and every reason.
    assert seen >= {
        "cool",
        "heat",
        "idle",
        "holding comfort range",
        "pre-cooling",
        "pre-heating",
        "coasting through high price",
    }


def _expected_limits(inp: PlanInput) -> tuple[list[float], list[float]]:
    """The limits each state 0..N must meet, written out independently.

    State j (1..N-1) lies between steps j-1 and j and must meet both; where
    the two do not overlap it meets step j's alone. The final state meets the
    last step's limits.
    """
    lims = inp.limits
    n = len(lims)
    lo = [lims[0].min_temp]
    hi = [lims[0].max_temp]
    for j in range(1, n):
        a, b = lims[j - 1], lims[j]
        both_lo = max(a.min_temp, b.min_temp)
        both_hi = min(a.max_temp, b.max_temp)
        if both_lo > both_hi:
            both_lo, both_hi = b.min_temp, b.max_temp
        lo.append(both_lo)
        hi.append(both_hi)
    lo.append(lims[-1].min_temp)
    hi.append(lims[-1].max_temp)
    return lo, hi


def _final_state(inp: PlanInput, plan: Plan) -> float:
    # The fitted params, or the surrogate when there are none.
    p, last = _model(inp.params, inp.unit), plan.steps[-1]
    return (
        last.t_pred
        + p.a * (inp.t_out[-1] - last.t_pred)
        + p.g
        + p.c_cool * last.e_cool
        + p.c_heat * last.e_heat
    )


def _assert_no_dip(inp: PlanInput, plan: Plan, label: str) -> None:
    """Cooling never ends below its state's minimum, heating never above."""
    lo, hi = _expected_limits(inp)
    states = _states(plan) + [_final_state(inp, plan)]
    for k, step in enumerate(plan.steps):
        if step.e_cool > 0:
            assert states[k + 1] >= lo[k + 1] - EPS, label
        if step.e_heat > 0:
            assert states[k + 1] <= hi[k + 1] + EPS, label


def test_capacity_limited_sweep():
    # Small HVAC against extreme weather: comfort is often lost. Where a state
    # ends outside its limits the step before it ran at full power, the band
    # points the device the right way, and `feasible` follows its definition.
    rng = random.Random(20261203)
    outcomes = set()
    for unit, name in ((UNIT_F, "F"), (UNIT_C, "C")):
        k = 1.0 if unit == UNIT_F else 5 / 9

        def conv(x: float, unit: str = unit) -> float:
            return x if unit == UNIT_F else (x - 32) * 5 / 9

        for weather in ("hot", "cold"):
            for _ in range(6):
                n = 48
                start = datetime(2026, 7, 1, rng.randrange(24), 0, tzinfo=LOCAL)
                base = rng.uniform(100, 118) if weather == "hot" else rng.uniform(-20, 15)
                t_out = [conv(base + 6 * math.sin(2 * math.pi * i / 96)) for i in range(n)]
                s = defaults_for_unit(unit)
                limits = [limits_at(s, start + i * STEP) for i in range(n)]
                p = _params(
                    g=0.05 * k,
                    c_cool=-0.8 * k,
                    c_heat=0.9 * k,
                    rmse=0.3 * k,
                    max_cool_kwh=rng.uniform(0.5, 1.0),
                    max_heat_kwh=rng.uniform(0.8, 1.6),
                )
                inp = _inp(
                    n,
                    start=start,
                    unit=unit,
                    params=p,
                    # Start inside the limits or past them on the weather's side.
                    t_in=conv(
                        rng.uniform(70.0, 80.0)
                        if weather == "hot"
                        else rng.uniform(65.0, 76.0)
                    ),
                    t_out=t_out,
                    limits=limits,
                    prices=_tou(start, n),
                    precondition_limit=s.precondition_limit,
                    min_gap=conv(32.0 + rng.choice([0.0, 2.0])) - conv(32.0),
                    supports_range=rng.random() < 0.7,
                )
                plan = plan_zone(inp)
                label = f"{name} {weather}"
                _assert_no_dip(inp, plan, label)
                lo, hi = _expected_limits(inp)
                states = _states(plan) + [_final_state(inp, plan)]
                for j in range(1, n + 1):
                    step = plan.steps[j - 1]
                    if weather == "hot" and states[j] > hi[j] + EPS:
                        assert step.e_cool == p.max_cool_kwh, label
                    if weather == "cold" and states[j] < lo[j] - EPS:
                        assert step.e_heat == p.max_heat_kwh, label
                if states[1] > hi[1] + EPS:
                    assert plan.high <= hi[1] + EPS < states[0], label
                if states[1] < lo[1] - EPS:
                    assert plan.low >= lo[1] - EPS > states[0], label

                def inside(t: float, j: int) -> bool:
                    return lo[j] - EPS <= t <= hi[j] + EPS

                failed = any(
                    not inside(states[j], j) and inside(states[j - 1], j)
                    for j in range(1, n + 1)
                )
                expected = not failed and inside(states[n], n)
                assert plan.feasible == expected, label
                outcomes.add(plan.feasible)
    assert outcomes == {True, False}  # both kinds of plan occur


def _hot_day(n: int = 48, start: datetime = NOON, **kw) -> PlanInput:
    return _inp(n, start=start, t_out=[95.0] * n, prices=_tou(start, n), **kw)


def test_precools_before_peak():
    plan = plan_zone(_hot_day(t_in=76.0))
    cool = [s.e_cool for s in plan.steps]
    hours = [s.t.hour for s in plan.steps]
    before = sum(e for e, h in zip(cool, hours, strict=True) if 15 <= h < 18)
    during = sum(e for e, h in zip(cool, hours, strict=True) if 18 <= h < 21)
    assert before > during
    # Re-plan at 16:00 from where the plan expected to be.
    k16 = hours.index(16)
    start16 = plan.steps[k16].t
    later = plan_zone(_hot_day(48 - k16, start=start16, t_in=plan.steps[k16].t_pred))
    assert later.reason.startswith("pre-cooling before 18:00")
    assert later.reason == "pre-cooling before 18:00 peak"
    assert later.steps[0].e_cool > 0


def test_flat_price_holds():
    tou = plan_zone(_hot_day(t_in=76.0))
    flat = plan_zone(_inp(48, t_in=76.0, t_out=[95.0] * 48))
    assert sum(s.e_cool for s in flat.steps) <= sum(s.e_cool for s in tou.steps) + EPS
    assert flat.reason in ("holding comfort range", "recovering to comfort range")
    assert flat.feasible


def test_no_params_is_cautious():
    plan = plan_zone(_inp(params=None, t_in=74.0, t_out=[74.0] * 48))
    assert plan.margin == 1.5
    assert 71.5 <= plan.low <= plan.high <= 76.5
    assert (plan.low, plan.high) == (71.5, 76.5)
    assert plan.feasible


def test_single_setpoint_mode():
    start = datetime(2026, 1, 15, 6, 0, tzinfo=LOCAL)
    plan = plan_zone(
        _inp(start=start, t_in=71.0, t_out=[25.0] * 48, supports_range=False)
    )
    assert plan.hvac_mode == "heat"
    assert plan.steps[0].e_heat > 0
    # The setpoint is `low` (heat): the predicted temperature after step 0.
    assert plan.low == _g(plan.steps[1].t_pred)


def test_starts_outside_band():
    p = _params()
    plan = plan_zone(_inp(t_in=80.0, t_out=[90.0] * 48, params=p))
    assert plan.reason == "recovering to comfort range"
    assert plan.steps[0].e_cool == p.max_cool_kwh
    assert plan.steps[0].e_heat == 0
    assert plan.feasible


def test_runtime_budget():
    n = 144
    start = datetime(2026, 7, 1, 0, 0, tzinfo=LOCAL)
    t_out = [80 + 15 * math.sin(2 * math.pi * k / 96) for k in range(n)]
    limits = [
        ComfortLimits(67.0 if (start + k * STEP).hour < 6 else 70.0, 78.0, 55.0)
        for k in range(n)
    ]
    inp = _inp(n, start=start, t_out=t_out, prices=_tou(start, n), limits=limits)
    plan_zone(inp)  # warm-up (imports, numpy dispatch)
    began = time.perf_counter()
    plan = plan_zone(inp)
    elapsed = time.perf_counter() - began
    assert len(plan.steps) == n
    assert elapsed < 2.0


# --- R9.1 indexing --------------------------------------------------------------


def test_step_times_values_and_state_indexing():
    n = 8
    prices = [0.1 * (k + 1) for k in range(n)]
    limits = [ComfortLimits(69.0 + k * 0.1, 78.0, 55.0) for k in range(n)]
    plan = plan_zone(_inp(n, prices=prices, limits=limits, t_in=73.3))
    assert len(plan.steps) == n
    for k, s in enumerate(plan.steps):
        assert s.t == NOON + k * STEP
        assert s.t.tzinfo is LOCAL
        assert s.price == prices[k]
        assert (s.low, s.high) == (limits[k].min_temp, limits[k].max_temp)
        assert s.e_cool == 0 or s.e_heat == 0
    assert plan.steps[0].t_pred == 73.3  # state 0 is t_in itself
    # Later states are the continuous predictions, never snapped to the grid.
    p = _params()
    t1 = 73.3 + p.a * (75.0 - 73.3) + p.g + p.c_cool * plan.steps[0].e_cool
    assert plan.steps[1].t_pred == pytest.approx(t1 + p.c_heat * plan.steps[0].e_heat)


def test_step_times_are_absolute_across_dst():
    # 2026-11-01 01:00 EDT; the clocks go back at 02:00 EDT -> 01:00 EST.
    start = datetime(2026, 11, 1, 1, 0, tzinfo=NY)
    plan = plan_zone(_inp(12, start=start))
    for k, s in enumerate(plan.steps):
        assert s.t.astimezone(UTC) == start.astimezone(UTC) + k * STEP
        assert s.t.tzinfo is NY
    shown = [s.t.strftime("%H:%M") for s in plan.steps[3:6]]
    assert shown == ["01:45", "01:00", "01:15"]


def test_single_step_horizon_uses_the_state_after_step_0():
    plan = plan_zone(_inp(1, t_in=77.5, t_out=[95.0]))
    assert len(plan.steps) == 1
    assert plan.steps[0].e_cool > 0
    assert plan.hvac_mode == MODE_HEAT_COOL
    # Cooling: high is the predicted state 1, low is the comfort minimum.
    assert plan.low == 70.0
    assert 72.0 <= plan.high <= 77.5  # within the margin band (rmse 0.3 -> 0.5)


def test_single_step_idle():
    plan = plan_zone(_inp(1, t_in=74.0, t_out=[74.0]))
    assert plan.steps[0].e_cool == plan.steps[0].e_heat == 0
    assert (plan.low, plan.high) == (70.5, 77.5)  # margin 0.5
    assert plan.reason == "holding comfort range"
    assert plan.cost == 0


# --- R9.2 actions and change penalty -------------------------------------------


def test_energies_are_quarters_of_the_maximum():
    p = _params(max_cool_kwh=1.2, max_heat_kwh=2.0)
    for t_out in (100.0, 10.0):
        plan = plan_zone(_inp(96, params=p, t_out=[t_out] * 96, prices=_tou(NOON, 96)))
        fractions = (0.0, 0.25, 0.5, 0.75, 1.0)
        for s in plan.steps:
            assert s.e_cool in {f * 1.2 for f in fractions}
            assert s.e_heat in {f * 2.0 for f in fractions}


def test_zero_prices_do_not_toggle_energy():
    # Cooling 0.5 kWh exactly offsets the gain, so a steady hold is available;
    # with free energy only the change penalty separates the options.
    p = _params(a=0.0, g=0.5, c_cool=-1.0, max_cool_kwh=1.0)
    plan = plan_zone(_inp(48, params=p, t_in=77.5, prices=[0.0] * 48))
    energies = [s.e_cool for s in plan.steps]
    changes = sum(1 for x, y in zip(energies, energies[1:]) if x != y)
    assert energies[0] == 0.5
    assert changes <= 1  # at most one change: stopping near the horizon end
    assert plan.cost == 0  # penalties never enter the cost


@pytest.mark.parametrize("t_out", [95.0, 88.0, 82.0])
def test_steady_hold_plans_the_analytic_hold_energy(t_out):
    # Flat prices and constant weather: after settling, the plan holds a
    # steady temperature, and its mean energy per step matches the energy that
    # exactly offsets the gain there, max(0, a*(t_out - T) + g) / |c_cool|.
    # (Snapping each step to the 0.5 F grid planned 0.375 kWh at 95 F against
    # about 0.53 kWh needed.)
    p = _params()
    n = 96
    plan = plan_zone(_inp(n, t_in=76.0, t_out=[t_out] * n, params=p))
    window = plan.steps[16:80]
    mean_t = sum(s.t_pred for s in window) / len(window)
    assert max(s.t_pred for s in window) - min(s.t_pred for s in window) < 0.6
    planned = sum(s.e_cool for s in window) / len(window)
    analytic = max(0.0, p.a * (t_out - mean_t) + p.g) / abs(p.c_cool)
    assert planned == pytest.approx(analytic, rel=0.05)


def test_prefers_idle_when_nothing_is_needed():
    p = _params(a=0.0, g=0.0)
    plan = plan_zone(_inp(24, params=p, t_in=74.0, prices=[0.0] * 24))
    assert all(s.e_cool == s.e_heat == 0 for s in plan.steps)


def test_plans_are_deterministic():
    inp = _hot_day(t_in=76.0)
    assert plan_zone(inp) == plan_zone(inp)


def test_wrong_signed_params_fall_back_to_the_surrogate():
    # c_cool >= 0 would make "cooling" heat the house in the plan.
    bad = _params(c_cool=0.3, low_confidence=True)
    plan = plan_zone(_inp(t_in=80.0, t_out=[90.0] * 48, params=bad))
    assert plan.margin == 1.5
    assert plan.steps[0].e_cool == 1.0  # the surrogate's maximum
    assert plan.steps[1].t_pred < 80.0


# --- R9.3 penalties and feasibility ---------------------------------------------


def test_unreachable_comfort_is_infeasible_with_max_effort():
    p = _params(max_cool_kwh=0.2)  # 0.16 F per step against a 0.7 F gain
    plan = plan_zone(_inp(24, params=p, t_in=77.0, t_out=[110.0] * 24))
    assert not plan.feasible
    assert all(s.e_cool == 0.2 for s in plan.steps)
    assert plan.cost == pytest.approx(0.2 * OFF_PEAK * 24)


def test_never_reaching_comfort_is_infeasible():
    p = _params(max_cool_kwh=0.5)
    plan = plan_zone(_inp(8, params=p, t_in=95.0, t_out=[100.0] * 8))
    assert plan.reason == "recovering to comfort range"
    assert not plan.feasible
    assert all(s.e_cool == 0.5 for s in plan.steps)


def test_recovery_prefix_does_not_make_a_plan_infeasible():
    plan = plan_zone(_inp(24, t_in=82.0, t_out=[90.0] * 24))
    assert plan.feasible
    states = _states(plan)
    first_inside = next(i for i, t in enumerate(states) if 70 <= t <= 78)
    assert first_inside > 1
    assert all(plan.steps[k].e_cool == 1.5 for k in range(first_inside - 1))
    assert all(70 <= t <= 78 for t in states[first_inside:])


def test_holds_inside_the_margin_when_possible():
    plan = plan_zone(_inp(96, t_in=74.0, t_out=[95.0] * 96, prices=_tou(NOON, 96)))
    assert all(70.5 <= t <= 77.5 for t in _states(plan))


def test_narrow_limits_drop_the_margin():
    narrow = ComfortLimits(73.0, 75.5, 55.0)  # narrower than 2 x 1.5
    plan = plan_zone(
        _inp(24, params=None, t_in=74.0, t_out=[74.0] * 24, limits=[narrow] * 24)
    )
    assert plan.feasible
    assert (plan.low, plan.high) == (73.0, 75.5)


# --- R9.4 / R9.5 recovery and the grid ------------------------------------------


@pytest.mark.parametrize("t_in", [70.0, 78.0])
def test_t_in_on_a_limit_is_not_recovering(t_in):
    plan = plan_zone(_inp(t_in=t_in, t_out=[74.0] * 48))
    assert plan.reason != "recovering to comfort range"


@pytest.mark.parametrize("t_in", [69.9, 78.1])
def test_t_in_just_outside_is_recovering(t_in):
    plan = plan_zone(_inp(t_in=t_in, t_out=[74.0] * 48))
    assert plan.reason == "recovering to comfort range"
    assert plan.feasible


def test_cold_start_heats_at_max():
    plan = plan_zone(_inp(t_in=60.0, t_out=[30.0] * 48))
    assert plan.reason == "recovering to comfort range"
    assert plan.steps[0].e_heat == 2.5
    # Heating: low would be state 1 (61.7), clamped to the comfort limits.
    assert plan.steps[1].t_pred == pytest.approx(60.0 + 0.02 * -30 + 0.05 + 2.25)
    assert (plan.low, plan.high) == (70.0, 78.0)


def test_t_in_beyond_the_grid_extends_it():
    plan = plan_zone(_inp(96, t_in=95.0, t_out=[95.0] * 96))
    assert plan.steps[0].t_pred == 95.0
    assert plan.steps[1].t_pred == pytest.approx(95.0 - 1.2 + 0.05)
    assert plan.feasible


def test_t_in_far_outside_the_grid():
    began = time.perf_counter()
    plan = plan_zone(_inp(96, t_in=1.0e6, t_out=[95.0] * 96))
    assert time.perf_counter() - began < 2.0
    assert plan.steps[0].t_pred == 1.0e6
    assert plan.reason == "recovering to comfort range"
    assert plan.steps[0].e_cool == 1.5
    assert not plan.feasible
    plan = plan_zone(_inp(96, t_in=-1.0e6, t_out=[30.0] * 96))
    assert plan.steps[0].e_heat == 2.5
    assert not plan.feasible


def test_states_beyond_the_grid_are_true_predictions():
    # Idle in 200 F weather leaves any sensible grid; the cost-to-go is taken
    # at the grid edge, but the reported states are the model's predictions.
    p = _params(max_cool_kwh=0.0)
    plan = plan_zone(_inp(24, params=p, t_out=[200.0] * 24))
    t = 74.0
    for s in plan.steps:
        assert s.t_pred == pytest.approx(t)
        t = t + 0.02 * (200.0 - t) + 0.05
    assert not plan.feasible


# --- R9.6 pre-conditioning bound ------------------------------------------------


def test_precooling_never_goes_below_the_precondition_limit():
    p = _params(max_cool_kwh=3.0)
    prices = _tou(NOON, 48)
    plan = plan_zone(_inp(48, params=p, t_out=[95.0] * 48, prices=prices, t_in=76.0))
    states = _states(plan) + [None]
    for k, s in enumerate(plan.steps[:-1]):
        if s.e_cool > 0:
            assert states[k + 1] >= 74.0
    assert min(_states(plan)) <= 75.0  # it does pre-cool, close to the bound
    # Without the bound it pre-cools further.
    free = plan_zone(_inp(48, params=p, t_out=[95.0] * 48, prices=prices, t_in=76.0,
                          precondition_limit=60.0))
    assert min(_states(free)) < 74.0


def test_preheating_never_goes_above_the_precondition_limit():
    start = datetime(2026, 1, 15, 3, 0, tzinfo=LOCAL)
    prices = _tou(start, 48, peak_from=6, peak_to=9)
    plan = plan_zone(
        _inp(48, start=start, t_out=[20.0] * 48, prices=prices, t_in=71.0,
             precondition_limit=73.0)
    )
    states = _states(plan)
    for k, s in enumerate(plan.steps[:-1]):
        if s.e_heat > 0:
            assert states[k + 1] <= 73.0
    assert 72.5 < max(states[1:]) <= 73.0


def _cooling_ends(plan: Plan) -> list[float]:
    """The temperatures the plan's cooling steps end at."""
    states = _states(plan)
    return [states[k + 1] for k, s in enumerate(plan.steps[:-1]) if s.e_cool > 0]


def test_off_grid_precondition_limit_binds_pre_cooling():
    # A small AC pre-cools before the 18:00 peak; an off-grid 74.3 bound is
    # exactly where it stops (with a 73.0 bound it pre-cools further).
    p = _params(max_cool_kwh=1.0)
    kw = {"params": p, "t_out": [95.0] * 48, "prices": _tou(NOON, 48), "t_in": 76.0}
    plan = plan_zone(_inp(48, precondition_limit=74.3, **kw))
    assert plan.feasible
    assert min(_cooling_ends(plan)) >= 74.3 - EPS
    assert min(_cooling_ends(plan)) < 74.3 + 0.1  # the bound binds
    free = plan_zone(_inp(48, precondition_limit=73.0, **kw))
    assert min(_cooling_ends(free)) < 74.0


def test_cooling_band_never_rounds_below_the_precondition_limit():
    # C defaults (pc 23.3): state 1 is 23.31, which rounds to 23.25 on the
    # 0.25 C grid, below the bound; the band high rounds toward it instead.
    k = 5 / 9
    p = _params(g=0.05 * k, c_cool=-0.8 * k, c_heat=0.9 * k, max_cool_kwh=0.5)
    start = datetime(2026, 7, 1, 14, 0, tzinfo=LOCAL)
    d = defaults_for_unit(UNIT_C)
    assert d.precondition_limit == 23.3
    plan = plan_zone(
        _inp(24, start=start, unit=UNIT_C, params=p, t_in=23.27,
             t_out=[(95.0 - 32) * k] * 24, prices=_tou(start, 24),
             limits=[ComfortLimits(d.min_temp_awake, d.max_temp, 55.0)] * 24,
             precondition_limit=d.precondition_limit, min_gap=0.0)
    )
    assert plan.steps[0].e_cool > 0
    assert _g(plan.steps[1].t_pred, 0.25) < 23.3  # plain rounding would undercut
    assert plan.high == 23.5
    assert plan.high >= d.precondition_limit


@pytest.mark.parametrize(
    ("kind", "t1", "floor", "ceiling", "band"),
    [
        # Heating to 70.3 under a 70.4 bound: 70.5 would overshoot it.
        (_HEAT, 70.3, -math.inf, 70.4, (70.0, 78.0)),
        (_HEAT, 70.2, -math.inf, 70.4, (70.0, 78.0)),
        (_HEAT, 70.3, -math.inf, math.inf, (70.5, 78.0)),  # no bound (relaxed)
        # Cooling to 74.22 over a 74.2 bound: 74.0 would undercut it.
        (_COOL, 74.22, 74.2, math.inf, (70.0, 74.5)),
        (_COOL, 74.22, -math.inf, math.inf, (70.0, 74.0)),  # no bound (relaxed)
        (_COOL, 74.6, 74.2, math.inf, (70.0, 74.5)),
    ],
)
def test_band_rounds_toward_the_precondition_bound(kind, t1, floor, ceiling, band):
    c = _check_input(_inp(1, min_gap=0.0))
    m = _model(c.params, c.unit)
    kinds, e_cool, e_heat = _actions(m)
    action = int(np.flatnonzero(kinds == kind)[0])
    sol = _Solution([74.0, t1], [action], kinds, e_cool, e_heat, floor, ceiling)
    assert _band(c, m, sol, 70.0, 78.0) == band


# --- I1 comfort over the pre-conditioning bound --------------------------------


def _extreme_heat(max_cool_kwh: float, pc: float = 74.0) -> Plan:
    """Probe scenario: an afternoon peaking at 115 F against a small AC."""
    n = 96
    start = datetime(2026, 7, 1, 8, 0, tzinfo=LOCAL)
    t_out = [90 + 25 * max(0.0, math.sin(math.pi * (k - 8) / 56)) for k in range(n)]
    return plan_zone(
        _inp(n, start=start, t_in=76.0, t_out=t_out, precondition_limit=pc,
             params=_params(max_cool_kwh=max_cool_kwh))
    )


def test_precondition_bound_gives_way_to_comfort():
    # With the 74 F bound the house reaches 78.03 F at the peak; pre-cooling
    # below 74 keeps it inside, so the bound is dropped.
    plan = _extreme_heat(0.8)
    assert plan.feasible
    assert max(_states(plan)) <= 78.0 + EPS
    assert min(_states(plan)) < 74.0  # it pre-cooled past the bound
    assert plan == _extreme_heat(0.8, pc=70.0)


def test_unavoidable_excursion_keeps_the_smaller_one():
    plan = _extreme_heat(0.7)
    assert not plan.feasible
    # The relaxed plan (pre-cooling past 74) peaks lower than the bounded one.
    assert max(_states(plan)) < 80.0
    assert max(_states(plan)) == max(_states(_extreme_heat(0.7, pc=70.0)))


# --- I2 / M5 / I3: state limits and feasibility --------------------------------


def _winter(start: datetime, t_in: float, n: int = 48, **kw) -> Plan:
    """Default F settings (sleep 23:00-06:00 at 67, awake at 70), 10 F out."""
    s = defaults_for_unit(UNIT_F)
    limits = [limits_at(s, start + i * STEP) for i in range(n)]
    return plan_zone(_inp(n, start=start, t_in=t_in, t_out=[10.0] * n,
                          limits=limits, **kw))


WAKE = datetime(2026, 1, 15, 5, 45, tzinfo=LOCAL)  # the 06:00 minimum is 70
BEDTIME = datetime(2026, 1, 15, 22, 45, tzinfo=LOCAL)  # 70 until 23:00, then 67


@pytest.mark.parametrize("t_in", [71.0, 72.0, 72.5])
def test_wake_up_band_meets_the_coming_minimum(t_in):
    # State 1 is 06:00: it must meet the awake minimum, and so must the band.
    plan = _winter(WAKE, t_in)
    assert plan.steps[1].t_pred >= 70.0
    if plan.steps[0].e_heat == 0:
        assert plan.low >= 70.0 + plan.margin
    else:
        assert plan.low >= 70.0
    assert plan.feasible


def test_wake_up_from_below_the_coming_minimum_heats_and_is_feasible():
    # 68 is inside the 67 sleep limits; 06:00 steps the minimum up to 70.
    plan = _winter(WAKE, 68.0)
    assert plan.steps[0].e_heat == 2.5
    assert plan.low >= 70.0 and plan.hvac_mode == MODE_HEAT_COOL
    assert plan.steps[1].t_pred < 70.0  # the step-up cannot be met at once
    assert plan.feasible  # ... which is not a capacity failure


def test_bedtime_recovery_reason_action_and_band_agree():
    # 69 at 22:45 is below the awake minimum; state 1 (23:00) must meet
    # both steps' limits, so the plan heats, as the band and reason say.
    plan = _winter(BEDTIME, 69.0)
    assert plan.reason == "recovering to comfort range"
    assert plan.steps[0].e_heat > 0
    assert plan.low >= 70.0
    single = _winter(BEDTIME, 69.0, supports_range=False)
    assert single.hvac_mode == MODE_HEAT and single.steps[0].e_heat > 0


@pytest.mark.parametrize("t_in", [68.0, 69.5])
def test_wake_up_step_up_reason_is_recovering(t_in):
    # Inside the 67 sleep minimum but below the 06:00 awake minimum of 70
    # (R9.4 as amended): the plan heats towards it, and says so.
    plan = _winter(WAKE, t_in)
    assert plan.steps[0].e_heat > 0
    assert plan.reason == "recovering to comfort range"


def test_non_overlapping_limit_step_meets_the_new_limits():
    # 67-72 then 74-78: state 4 cannot meet both, so it meets the new limits.
    n = 48
    limits = [(67.0, 72.0)] * 4 + [(74.0, 78.0)] * (n - 4)
    inp = _inp(n, t_in=70.0, t_out=[95.0] * n,
               limits=[ComfortLimits(lo, hi, 55.0) for lo, hi in limits])
    lo, hi = _expected_limits(inp)
    assert (lo[3], hi[3]) == (67.0, 72.0)
    assert (lo[4], hi[4]) == (74.0, 78.0)
    assert (lo[5], hi[5]) == (74.0, 78.0)
    plan = plan_zone(inp)
    states = _states(plan) + [_final_state(inp, plan)]
    assert all(lo[j] - EPS <= t <= hi[j] + EPS for j, t in enumerate(states))
    assert plan.feasible
    _assert_no_dip(inp, plan, "non-overlap")


def test_no_voluntary_dip_keeps_a_118_f_day_feasible():
    # 70 F nights, a 118 F afternoon and a 0.8 kWh AC. Cooling may not dip
    # below the 70 minimum to bank cold, yet the house stays inside 70-78.
    n = 144
    start = datetime(2026, 7, 1, 0, 0, tzinfo=LOCAL)
    t_out = [
        70 + (118 - 70) * max(0.0, math.sin(math.pi * (k - 36) / 64))
        if 36 <= k < 100 else 70.0
        for k in range(n)
    ]
    inp = _inp(n, start=start, t_in=72.0, t_out=t_out,
               params=_params(max_cool_kwh=0.8))
    plan = plan_zone(inp)
    assert plan.feasible
    assert max(_states(plan)) == pytest.approx(77.5, abs=0.1)
    _assert_no_dip(inp, plan, "118 F")


def test_capacity_failure_is_infeasible():
    plan = _extreme_heat(0.65)
    states = _states(plan)
    assert states[0] < 78.0 and max(states) > 78.0
    assert not plan.feasible


def test_cold_snap_beyond_capacity_is_infeasible_with_max_heat():
    plan = plan_zone(_inp(48, start=WAKE, t_in=69.0, t_out=[-10.0] * 48,
                          params=_params(max_heat_kwh=1.2)))
    assert not plan.feasible
    assert all(s.e_heat == 1.2 for s in plan.steps)


def test_single_setpoint_idle_follows_the_next_planned_action():
    # Idle now, but the plan heats later: a single setpoint is set to heat.
    plan = _winter(WAKE, 72.5, supports_range=False)
    assert plan.steps[0].e_heat == plan.steps[0].e_cool == 0
    assert any(s.e_heat > 0 for s in plan.steps)
    assert plan.hvac_mode == MODE_HEAT


# --- M6 / M7 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [{"a": 1.0}, {"a": 1.5}, {"a": -0.01}, {"a": math.nan}, {"g": math.inf},
     {"g": math.nan}],
    ids=["a=1", "a=1.5", "a<0", "a=nan", "g=inf", "g=nan"],
)
def test_unusable_params_fall_back_to_the_surrogate(changes):
    plan = plan_zone(_inp(t_in=80.0, t_out=[90.0] * 48, params=_params(**changes)))
    assert plan.margin == 1.5
    assert plan.steps[0].e_cool == 1.0  # the surrogate's maximum
    assert all(math.isfinite(t) for t in _states(plan))


@pytest.mark.parametrize(
    ("unit", "gap", "message"),
    [
        (UNIT_F, 10.0, "min_gap must be less than 10, got 10"),
        (UNIT_C, 5.6, "min_gap must be less than 5.6, got 5.6"),
    ],
    ids=["F", "C"],
)
def test_min_gap_must_be_below_10_f(unit, gap, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        plan_zone(_inp(unit=unit, min_gap=gap))
    with pytest.raises(ValueError, match=re.escape(message)):
        safe_band(AWAKE, True, 74.0, gap, unit)
    plan_zone(_inp(unit=unit, min_gap=gap - 0.1,
                   limits=[ComfortLimits(10.0, 30.0, 55.0)] * 48, t_in=20.0,
                   t_out=[20.0] * 48, precondition_limit=20.0))


@pytest.mark.parametrize("unit", [UNIT_F, UNIT_C], ids=["F", "C"])
def test_precondition_limit_at_the_comfort_minimum_still_holds_it(unit):
    # Heating may not end above max(precondition_limit, lower); with both on
    # the comfort minimum, the quarter-power steps need room above it to hold
    # it (found by a random sweep).
    k = 1.0 if unit == UNIT_F else 5 / 9

    def conv(x: float) -> float:
        return x if unit == UNIT_F else (x - 32) * 5 / 9

    limits = [ComfortLimits(conv(72.0), conv(74.5), 55.0)] * 48  # no margin
    p = _params(g=0.05 * k, c_cool=-0.8 * k, c_heat=0.9 * k, rmse=None)
    plan = plan_zone(
        _inp(48, unit=unit, params=p, t_in=conv(73.0), t_out=[conv(0.0)] * 48,
             limits=limits, precondition_limit=conv(72.0), min_gap=0.0)
    )
    assert plan.feasible
    assert all(conv(72.0) <= t <= conv(74.5) for t in _states(plan))


def test_limits_below_the_precondition_limit_allow_cooling_further():
    sleep = ComfortLimits(67.0, 72.0, 55.0)  # max below the 74 limit
    plan = plan_zone(_inp(24, t_in=73.0, t_out=[90.0] * 24, limits=[sleep] * 24))
    assert plan.feasible
    # After the first step (recovery from 73), it holds below the 72 maximum.
    assert all(t <= 72.0 for t in _states(plan)[2:])


# --- R9.7 surrogate ------------------------------------------------------------


def test_surrogate_in_celsius():
    limits = [ComfortLimits(21.0, 25.5, 55.0)] * 24
    plan = plan_zone(
        _inp(24, unit=UNIT_C, params=None, t_in=23.0, t_out=[23.0] * 24, limits=limits,
             precondition_limit=23.5, min_gap=1.0)
    )
    assert plan.margin == 0.8  # temp_delta(C, 1.5)
    assert (plan.low, plan.high) == (22.0, 24.5)  # 21.8 / 24.7 rounded inward
    hot = plan_zone(
        _inp(24, unit=UNIT_C, params=None, t_in=27.0, t_out=[30.0] * 24, limits=limits,
             precondition_limit=23.5, min_gap=1.0)
    )
    assert hot.steps[0].e_cool == 1.0
    # Surrogate: -0.5 * 5/9 C per kWh, drift 0.02 * 3 C.
    assert hot.steps[1].t_pred == pytest.approx(27.0 + 0.06 - 5 / 18, abs=0.125)


def test_fitted_margin_comes_from_the_model():
    assert plan_zone(_inp(params=_params(rmse=0.6))).margin == pytest.approx(0.9)
    assert plan_zone(_inp(params=_params(rmse=None))).margin == 1.5
    assert plan_zone(_inp(params=_params(low_confidence=True))).margin == 1.5


# --- R9.8 single setpoint and prev_mode -----------------------------------------


@pytest.mark.parametrize("prev_mode", [MODE_HEAT, MODE_COOL])
def test_single_setpoint_idle_keeps_prev_mode(prev_mode):
    plan = plan_zone(
        _inp(t_in=74.0, t_out=[74.0] * 48, supports_range=False, prev_mode=prev_mode)
    )
    assert plan.steps[0].e_cool == plan.steps[0].e_heat == 0
    assert plan.hvac_mode == prev_mode


@pytest.mark.parametrize(
    ("t_in", "prev_mode", "mode"),
    [
        (74.0, None, MODE_COOL),
        (73.5, None, MODE_HEAT),
        (74.0, MODE_HEAT_COOL, MODE_COOL),
    ],
)
def test_single_setpoint_idle_without_prev_mode_uses_the_midpoint(
    t_in, prev_mode, mode
):
    plan = plan_zone(
        _inp(t_in=t_in, t_out=[t_in] * 48, supports_range=False, prev_mode=prev_mode,
             params=_params(a=0.0, g=0.0))
    )
    assert plan.steps[0].e_cool == plan.steps[0].e_heat == 0
    assert plan.hvac_mode == mode


def test_single_setpoint_cooling():
    plan = plan_zone(_inp(t_in=77.5, t_out=[95.0] * 48, supports_range=False,
                          prev_mode=MODE_HEAT))
    assert plan.hvac_mode == MODE_COOL
    assert plan.high == _g(plan.steps[1].t_pred)


def test_range_mode_is_always_heat_cool():
    for t_out in (100.0, 74.0, 10.0):
        plan = plan_zone(_inp(t_out=[t_out] * 48, prev_mode=MODE_COOL))
        assert plan.hvac_mode == MODE_HEAT_COOL


# --- band mapping and R9.9 min_gap ----------------------------------------------


def test_heating_band_and_cooling_band():
    cold = plan_zone(_inp(t_in=71.0, t_out=[20.0] * 48))
    assert cold.steps[0].e_heat > 0
    assert (cold.low, cold.high) == (_g(cold.steps[1].t_pred), 78.0)
    hot = plan_zone(_inp(t_in=77.5, t_out=[100.0] * 48))
    assert hot.steps[0].e_cool > 0
    assert (hot.low, hot.high) == (70.0, _g(hot.steps[1].t_pred))


def test_band_rounds_to_the_grid_inside_off_grid_limits():
    limits = [ComfortLimits(70.2, 77.9, 55.0)] * 48
    hot = plan_zone(_inp(t_in=77.5, t_out=[100.0] * 48, limits=limits))
    assert hot.low == 70.5  # limits.min rounded onto the grid, inside the limits
    idle = plan_zone(_inp(t_in=74.0, t_out=[74.0] * 48, limits=limits,
                          params=_params(rmse=0.4)))
    assert (idle.low, idle.high) == (71.0, 77.0)  # 70.8 / 77.3, rounded inward


@pytest.mark.parametrize(
    ("kind", "low", "high", "expected"),
    [
        # Cooling: low sits on the comfort minimum, so the gap raises high.
        (_COOL, 73.0, 75.0, (73.0, 76.0)),
        # Cooling with room below low: low moves down first.
        (_COOL, 74.0, 75.0, (73.0, 76.0)),
        (_COOL, 75.0, 76.5, (73.5, 76.5)),
        # Heating mirrors it: high moves up first, then low down.
        (_HEAT, 75.5, 78.0, (75.0, 78.0)),
        (_HEAT, 75.5, 77.0, (75.0, 78.0)),
        (_HEAT, 74.0, 75.0, (74.0, 77.0)),
        # Idle opens both ends by half, rounding outward onto the grid.
        (_IDLE, 75.0, 76.0, (74.0, 77.0)),
        (_IDLE, 75.0, 75.5, (73.5, 77.0)),
        # ... and shifts to the other side at a limit.
        (_IDLE, 73.0, 74.0, (73.0, 76.0)),
        (_IDLE, 77.0, 78.0, (75.0, 78.0)),
        # Wide enough already: unchanged.
        (_COOL, 73.0, 76.0, (73.0, 76.0)),
        (_IDLE, 74.0, 77.5, (74.0, 77.5)),
    ],
)
def test_open_gap(kind, low, high, expected):
    assert _open_gap(low, high, kind, 73.0, 78.0, 3.0, 0.5) == expected


def test_open_gap_stops_at_limits_narrower_than_the_gap():
    assert _open_gap(72.5, 73.0, _IDLE, 72.0, 74.0, 3.0, 0.5) == (72.0, 74.0)
    assert _open_gap(72.0, 73.0, _COOL, 72.0, 74.0, 3.0, 0.5) == (72.0, 74.0)
    assert _open_gap(73.0, 74.0, _HEAT, 72.0, 74.0, 3.0, 0.5) == (72.0, 74.0)


def test_min_gap_widens_the_planned_band():
    limits = [ComfortLimits(70.0, 78.0, 55.0)] * 48
    p = _params(a=0.0, g=0.0, rmse=None)  # margin 1.5 -> 71.5-76.5
    plan = plan_zone(_inp(t_in=74.0, limits=limits, min_gap=7.0, params=p))
    assert (plan.low, plan.high) == (70.5, 77.5)
    plan = plan_zone(_inp(t_in=74.0, limits=limits, min_gap=7.25, params=p))
    assert (plan.low, plan.high) == (70.0, 78.0)  # rounded outward to the grid


@pytest.mark.parametrize(
    ("unit", "lo", "hi", "gap", "band"),
    [
        (UNIT_F, 72.0, 74.0, 3.0, (71.5, 74.5)),
        (UNIT_F, 72.0, 73.5, 3.0, (71.0, 74.5)),  # 71.25 / 74.25 rounded outward
        (UNIT_C, 22.0, 23.0, 1.7, (21.5, 23.5)),  # 21.65 / 23.35 rounded outward
    ],
    ids=["F", "F-off-grid", "C"],
)
def test_min_gap_wider_than_the_limits_widens_about_the_midpoint(
    unit, lo, hi, gap, band
):
    limits = [ComfortLimits(lo, hi, 55.0)] * 48
    mid = (lo + hi) / 2
    kw = {"t_in": mid, "t_out": [mid] * 48, "limits": limits, "min_gap": gap,
          "unit": unit, "params": _params(a=0.0, g=0.0), "precondition_limit": mid}
    plan = plan_zone(_inp(**kw))
    assert (plan.low, plan.high) == band
    single = plan_zone(_inp(**kw, supports_range=False))
    assert single.low >= lo and single.high <= hi  # no gap to keep


def test_single_setpoint_ignores_min_gap():
    limits = [ComfortLimits(76.0, 78.0, 55.0)] * 48
    kw = {"t_in": 78.0, "t_out": [100.0] * 48, "limits": limits, "min_gap": 3.0}
    ranged = plan_zone(_inp(**kw))
    single = plan_zone(_inp(**kw, supports_range=False))
    assert ranged.steps[0].e_cool > 0 and single.steps[0].e_cool > 0
    # The range band widens about the limits' midpoint to min_gap; the single
    # setpoint stays at (rounded) state 1.
    assert (ranged.low, ranged.high) == (75.5, 78.5)
    assert single.hvac_mode == MODE_COOL
    assert single.high == _g(single.steps[1].t_pred) < 78.0


# --- R9.10 safe_band -------------------------------------------------------------


def test_safe_band_range():
    assert safe_band(AWAKE, True, 74.0, 2.0, UNIT_F) == (MODE_HEAT_COOL, 71.5, 76.5)


def test_safe_band_shrinks_its_margin_to_keep_min_gap():
    lim = ComfortLimits(72.0, 76.0, 55.0)
    assert safe_band(lim, True, 74.0, 2.0, UNIT_F) == (MODE_HEAT_COOL, 73.0, 75.0)
    assert safe_band(lim, True, 74.0, 4.0, UNIT_F) == (MODE_HEAT_COOL, 72.0, 76.0)


@pytest.mark.parametrize(
    ("unit", "lim", "gap", "band"),
    [
        (UNIT_F, ComfortLimits(72.0, 76.0, 55.0), 5.0, (71.5, 76.5)),
        (UNIT_F, ComfortLimits(72.0, 73.5, 3.0), 3.0, (71.0, 74.5)),
        (UNIT_C, ComfortLimits(22.0, 23.0, 55.0), 1.7, (21.5, 23.5)),
    ],
    ids=["F", "F-off-grid", "C"],
)
def test_safe_band_widens_limits_narrower_than_min_gap(unit, lim, gap, band):
    assert safe_band(lim, True, 22.5, gap, unit) == (MODE_HEAT_COOL, *band)
    # A single setpoint has no gap: the limits as they are.
    _, low, high = safe_band(lim, False, 22.5, gap, unit)
    assert (low, high) == (lim.min_temp, lim.max_temp)


def test_safe_band_single_setpoint_uses_the_midpoint():
    assert safe_band(AWAKE, False, 74.0, 2.0, UNIT_F) == (MODE_COOL, 71.5, 76.5)
    assert safe_band(AWAKE, False, 73.9, 2.0, UNIT_F) == (MODE_HEAT, 71.5, 76.5)


def test_safe_band_celsius():
    lim = ComfortLimits(21.0, 25.5, 55.0)
    mode, low, high = safe_band(lim, True, 23.0, 1.0, UNIT_C)
    assert mode == MODE_HEAT_COOL
    assert (low, high) == pytest.approx((21.8, 24.7))


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((None, True, 74.0, 2.0, UNIT_F), "limits must be ComfortLimits, got None"),
        ((AWAKE, 1, 74.0, 2.0, UNIT_F), "supports_range must be True or False, got 1"),
        ((AWAKE, True, math.nan, 2.0, UNIT_F), "t_in must be a finite number, got nan"),
        ((AWAKE, True, 74.0, -1.0, UNIT_F), "min_gap must be at least 0, got -1"),
        ((AWAKE, True, 74.0, 2.0, "K"), "Unsupported temperature unit: K"),
        (
            (ComfortLimits(78.0, 70.0, 55.0), True, 74.0, 2.0, UNIT_F),
            "limits.min_temp (78) is above limits.max_temp (70)",
        ),
    ],
)
def test_safe_band_validation(args, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        safe_band(*args)


# --- R9.11 reasons ----------------------------------------------------------------


def test_precools_in_celsius():
    def conv(x: float) -> float:
        return (x - 32) * 5 / 9

    k = 5 / 9
    p = _params(g=0.05 * k, c_cool=-0.8 * k, c_heat=0.9 * k, rmse=0.3 * k)
    n = 48
    plan = plan_zone(
        _inp(n, unit=UNIT_C, params=p, t_in=conv(76.0), t_out=[conv(95.0)] * n,
             prices=_tou(NOON, n), limits=[ComfortLimits(conv(70), conv(78), 55)] * n,
             precondition_limit=conv(74.0), min_gap=1.0)
    )
    assert plan.margin == 0.3  # 1.5 x rmse is 0.25 C, below the 0.5 F (0.3 C) floor
    hours = [s.t.hour for s in plan.steps]
    cool = [s.e_cool for s in plan.steps]
    before = sum(e for e, h in zip(cool, hours, strict=True) if 15 <= h < 18)
    during = sum(e for e, h in zip(cool, hours, strict=True) if 18 <= h < 21)
    assert before > during
    assert plan.feasible


def test_coasting_through_high_price():
    start = datetime(2026, 7, 1, 18, 0, tzinfo=LOCAL)
    plan = plan_zone(_hot_day(24, start=start, t_in=74.0))
    assert plan.steps[0].e_cool == 0
    assert plan.reason == "coasting through high price until 21:00"


def test_no_coasting_without_a_later_lower_price():
    start = datetime(2026, 7, 1, 18, 0, tzinfo=LOCAL)
    inp = _inp(8, start=start, t_in=74.0, t_out=[95.0] * 8, prices=[PEAK] * 8)
    plan = plan_zone(inp)
    assert plan.reason == "holding comfort range"


def test_no_coasting_when_a_higher_price_is_within_3_hours():
    prices = [0.2] * 4 + [0.5] * 4 + [0.1] * 40
    plan = plan_zone(_inp(48, t_in=74.0, t_out=[74.0] * 48, prices=prices,
                          params=_params(a=0.0, g=0.0)))
    assert plan.reason == "holding comfort range"


def test_preheating_reason():
    start = datetime(2026, 1, 15, 4, 0, tzinfo=LOCAL)
    prices = _tou(start, 32, peak_from=6, peak_to=9)
    plan = plan_zone(_inp(32, start=start, t_out=[20.0] * 32, prices=prices, t_in=71.0))
    assert plan.steps[0].e_heat > 0
    assert plan.reason == "pre-heating before 06:00 peak"


def test_peak_more_than_6_hours_ahead_is_not_precooling():
    start = datetime(2026, 7, 1, 11, 45, tzinfo=LOCAL)  # peak at +6:15
    plan = plan_zone(_hot_day(48, start=start, t_in=77.5))
    assert plan.steps[0].e_cool > 0
    assert plan.reason == "holding comfort range"


def test_small_price_rise_is_not_a_peak():
    prices = [0.10] * 8 + [0.109] * 40
    plan = plan_zone(_inp(48, t_in=77.5, t_out=[95.0] * 48, prices=prices))
    assert plan.steps[0].e_cool > 0
    assert plan.reason == "holding comfort range"


def test_negative_price_now_needs_a_real_rise():
    prices = [-0.10] * 8 + [-0.095] * 8 + [0.3] * 32
    plan = plan_zone(_inp(48, t_in=77.5, t_out=[95.0] * 48, prices=prices))
    assert plan.steps[0].e_cool > 0
    assert plan.reason == "pre-cooling before 16:00 peak"


def test_reason_times_are_local_to_start():
    # Same instant as NOON-based 16:00 but expressed in UTC: the time shows in UTC.
    start = datetime(2026, 7, 1, 20, 0, tzinfo=UTC)  # 16:00 LOCAL
    prices = [OFF_PEAK] * 8 + [PEAK] * 12 + [OFF_PEAK] * 12
    plan = plan_zone(_inp(32, start=start, t_in=77.5, t_out=[95.0] * 32, prices=prices))
    assert plan.reason == "pre-cooling before 22:00 peak"


def test_reason_time_after_a_dst_change():
    # 00:00 EDT on 2026-11-01; +3 h of absolute time is 02:00 EST.
    start = datetime(2026, 11, 1, 0, 0, tzinfo=NY)
    prices = [OFF_PEAK] * 12 + [PEAK] * 12 + [OFF_PEAK] * 8
    plan = plan_zone(_inp(32, start=start, t_in=77.5, t_out=[95.0] * 32, prices=prices))
    assert plan.reason == "pre-cooling before 02:00 peak"


# --- R9.12 validation ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"start": datetime(2026, 7, 1, 12)},
            "start must be a datetime with a time zone",
        ),
        ({"t_in": math.inf}, "t_in must be a finite number, got inf"),
        ({"t_in": "74"}, "t_in must be a finite number, got a value of type str"),
        ({"unit": "F"}, "Unsupported temperature unit: F"),
        (
            {"precondition_limit": None},
            "precondition_limit must be a finite number, got None",
        ),
        ({"supports_range": 0}, "supports_range must be True or False, got 0"),
        ({"min_gap": -0.5}, "min_gap must be at least 0, got -0.5"),
        ({"min_gap": math.nan}, "min_gap must be a finite number, got nan"),
        ({"step": timedelta(0)}, "step must be a positive timedelta, got 0:00:00"),
        ({"step": 15}, "step must be a positive timedelta, got 15"),
        (
            {"step": timedelta(minutes=30)},
            "step must be 0:15:00 (the thermal model's step), got 0:30:00",
        ),
        (
            {"step": timedelta(minutes=15, seconds=1)},
            "step must be 0:15:00 (the thermal model's step), got 0:15:01",
        ),
        (
            {"prev_mode": "off"},
            "prev_mode must be cool, heat, heat_cool or None, got off",
        ),
        (
            {"prev_mode": 1},
            "prev_mode must be cool, heat, heat_cool or None, got 1",
        ),
        ({"limits": []}, "limits must hold at least one step"),
        ({"limits": None}, "limits must be a list, got None"),
        ({"limits": "abc"}, "limits must be a list, got a value of type str"),
        ({"t_out": [75.0] * 47}, "t_out must have 48 values (one per step), got 47"),
        ({"prices": [0.1] * 49}, "prices must have 48 values (one per step), got 49"),
        (
            {"t_out": [75.0] * 47 + [math.nan]},
            "t_out[47] must be a finite number, got nan",
        ),
        (
            {"prices": [0.1, True] + [0.1] * 46},
            "prices[1] must be a finite number, got a value of type bool",
        ),
        (
            {"limits": [AWAKE] * 47 + [None]},
            "limits[47] must be ComfortLimits, got None",
        ),
        (
            {"limits": [ComfortLimits(70.0, math.inf, 55.0)] * 48},
            "limits[0].max_temp must be a finite number, got inf",
        ),
        (
            {"limits": [AWAKE, ComfortLimits(75.0, 74.0, 55.0)] + [AWAKE] * 46},
            "limits[1].min_temp (75) is above limits[1].max_temp (74)",
        ),
        (
            {"params": "fit"},
            "params must be ThermalParams or None, got a value of type str",
        ),
        (
            {"params": _params(a="0.02")},
            "params.a must be a number, got a value of type str",
        ),
        (
            {"params": _params(c_cool=math.nan)},
            "params.c_cool must be a finite number, got nan",
        ),
        (
            {"params": _params(max_heat_kwh=-1.0)},
            "params.max_heat_kwh must be at least 0, got -1",
        ),
    ],
)
def test_validation(changes, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        plan_zone(_inp(**changes))


def test_input_must_be_a_plan_input():
    message = "inp must be a PlanInput, got a value of type dict"
    with pytest.raises(ValueError, match=message):
        plan_zone({})  # type: ignore[arg-type]


def test_sequences_of_any_kind_are_accepted():
    a = plan_zone(_inp(8, t_out=tuple([75.0] * 8), prices=np.full(8, 0.1)))
    b = plan_zone(_inp(8))
    assert a == b


def test_absurdly_wide_limits_are_rejected():
    limits = [ComfortLimits(-1.0e6, 1.0e6, 55.0)] * 4
    message = "limits span too many degrees to plan: -1000000 to 1000000"
    with pytest.raises(ValueError, match=re.escape(message)):
        plan_zone(_inp(4, limits=limits))


# --- stored heat --------------------------------------------------------------


def _heat_params(b: float = 0.15) -> ThermalParams:
    return dataclasses.replace(_params(), b=b)


def test_stored_heat_is_ignored_without_b_or_without_a_mass():
    plain = plan_zone(_inp())
    assert plan_zone(_inp(mass=90.0)) == plain
    assert plan_zone(_inp(params=_heat_params())) == plain


def test_a_warm_mass_warms_the_first_predicted_state():
    cool = plan_zone(_inp(params=_heat_params(), mass=74.0))
    warm = plan_zone(_inp(params=_heat_params(), mass=79.0))
    assert cool.steps[0].e_cool == warm.steps[0].e_cool == 0.0
    assert warm.steps[1].t_pred - cool.steps[1].t_pred == pytest.approx(0.75)


def test_a_warm_mass_needs_less_heating_on_a_cold_night():
    kw = {"t_in": 70.5, "t_out": [35.0] * 48, "precondition_limit": 72.0}
    plain = plan_zone(_inp(**kw))
    warm = plan_zone(_inp(params=_heat_params(), mass=76.0, **kw))
    assert sum(s.e_heat for s in warm.steps) < sum(s.e_heat for s in plain.steps)


def test_a_mass_without_usable_params_still_plans():
    assert plan_zone(_inp(params=None, mass=80.0)) == plan_zone(_inp(params=None))


def test_a_mass_that_is_not_a_number_is_refused():
    with pytest.raises(ValueError, match="mass"):
        plan_zone(_inp(mass=math.nan))

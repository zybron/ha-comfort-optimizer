"""Cost-optimal HVAC plan for one zone: a dynamic program over indoor temperature.

`plan_zone` runs every 15 minutes per zone. It looks N steps ahead (the
forecast outdoor temperatures, prices and comfort limits in a `PlanInput`)
and picks, for every step, one of nine actions: idle, or cooling or heating
at 1/4, 1/2, 3/4 or all of the zone's maximum step energy
(`ThermalParams.max_cool_kwh` / `max_heat_kwh`). Cooling and heating never
mix within a step.

States and indexing. State j is the indoor temperature at the start of step
j (j = 0..N); state 0 is `t_in`. Step k's action moves state k to state k+1
through `model.predict_step`, with step k's own outdoor temperature and
energy. State j (1..N-1) is the boundary between steps j-1 and j, so it is
judged against both: the higher of their minimums and the lower of their
maximums (limits[j] alone if they do not overlap). The final state N is
judged against `limits[N-1]` (see `_state_limits`). The penalties, margin
band, pre-conditioning bound and step-0 band all use these state limits.

Grid. The backward pass evaluates the best cost-to-go at the points of a
temperature grid (0.5 F or 0.25 C apart) for every previous action. From a
grid point, each action's predicted temperature is NOT snapped to the grid:
the cost-to-go there is interpolated linearly between the two neighbouring
grid points (and taken at the edge beyond the grid), so a change smaller
than a grid step still counts in full. The grid spans 2 F (converted)
beyond the lowest and highest comfort limits, widened to reach `t_in` (but
never more than 50 F beyond the limits).

Cost. A step costs its kWh times its price, plus 0.002 per kWh of change
from the previous step's energy (signed, heating positive and cooling
negative, so switching between them counts both; the energy before step 0
counts as 0). The dynamic-program state is (step, grid point, previous
action), so that change cost is exact. Comfort is a penalty, not a hard
rule, so the program never reaches a dead end: 1e6 per degree a state lies
outside its comfort limits plus 1e3 per degree it lies inside the limits but
within the safety margin of them. With prices of a few tenths per kWh this
means: never leave the limits if any action avoids it, recover from outside
them at full power, and keep clear of the margin unless that is impossible.
(Full power can be blocked when it would overshoot the opposite limit, see
the no-dip rule below; that only matters for limits narrower than about one
power step.)
Penalties apply to the predicted (continuous) temperature. The margin is
`model.margin_for(params)`; when a step's limits are narrower than twice the
margin, the limits themselves are used instead.

Pre-conditioning bound. A cooling step may not end below
min(precondition_limit, upper), and a heating step may not end above
max(precondition_limit, lower), where upper/lower are the margin band (or
the limits, when narrower) of the state it ends in, each moved into the band
by the larger of one grid step and the temperature change of one quarter of
the maximum energy. The actions change the temperature in steps of that
quarter, so an interval at least that wide always holds one of the reachable
temperatures; a bound on the band edge could leave no action that holds the
temperature there. Whether or not the bound applies, a cooling step may
never end below its state's minimum, nor a heating step above its maximum:
the device would not do it (the band never asks it to), so the plan must
not count on it. Idle is always allowed.

Ties. Actions are ordered idle first, then by increasing kWh (cooling
before heating at equal kWh). Among actions whose total cost is within 1e-9
of the best, the first in that order wins, so equal costs prefer idle, then
the smaller energy, and every run on the same input gives the same plan.

Result. The plan rolls forward from `t_in` itself, carrying the continuous
predicted temperature: at every step it takes the action with the lowest
stage cost plus change cost plus interpolated cost-to-go from the actual
temperature (the same tie rule). It is not `feasible` (comfort at risk) when
some state j >= 1 lies outside its limits although state j-1 was inside
those same limits (a capacity failure, not a recovery or a step up of the
limits), or the final state lies outside limits[N-1]. A `t_in` beyond the
grid's reach is planned with the cost-to-go taken at the grid edge; its
states are still true predictions.

Comfort wins. If the plan is not feasible, it is solved again without the
pre-conditioning bound; that plan is used if it is feasible, or else if its
total excursion outside the limits (degrees, summed over states 1..N) is
smaller. `Plan.cost` is the energy cost only, never the penalties. The band
to set now comes from step 0's action and state 1 (see `_band`), and
`reason` from the first matching rule (see `_reason`).

Without usable `params` (none; a cooling or heating coefficient with the
wrong sign, which would make "cooling" warm the house; `a` outside [0, 1);
or a non-finite `a` or `g`) the plan uses a cautious surrogate: a=0.02,
g=0, c_cool=-0.5, c_heat=0.5 degrees F per kWh (scaled by 5/9 in C),
1.0 kWh maximum per step, and the full 1.5 F margin.

The thermal parameters are per 15-minute step (see `model`), so `step` must
be `model.STEP`.

Standard library and numpy only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

import numpy as np

from .comfort import temp_delta
from .model import STEP, margin_for, next_mass, predict_step
from .types import ComfortLimits, Plan, PlanInput, PlanStep, ThermalParams
from .validation import (
    UNIT_C,
    UNIT_F,
    check_aware,
    check_bool,
    check_finite,
    check_positive_timedelta,
    check_unit,
    describe,
    finite_float,
    fmt_value,
    is_real_number,
)

MODE_HEAT_COOL = "heat_cool"
MODE_HEAT = "heat"
MODE_COOL = "cool"
HVAC_MODES = (MODE_COOL, MODE_HEAT, MODE_HEAT_COOL)

REASON_RECOVERING = "recovering to comfort range"
REASON_HOLDING = "holding comfort range"

# Planned step energies, as fractions of the zone's maximum step energy.
ENERGY_FRACTIONS = (0.25, 0.5, 0.75, 1.0)
# Grid spacing per unit (0.25 C is about 0.5 F).
GRID_STEP = {UNIT_F: 0.5, UNIT_C: 0.25}
# The grid reaches this far (degrees F) beyond the lowest and highest limits.
GRID_PAD_F = 2.0
# ...and is widened to reach t_in, but at most this far (degrees F).
GRID_REACH_F = 50.0
# A plan over more grid points than this is refused (absurd limits).
MAX_GRID_POINTS = 2000
# Penalties per degree: outside the comfort limits, and inside them but
# within the margin.
OUTSIDE_PENALTY = 1e6
MARGIN_PENALTY = 1e3
# Cost per kWh of change in signed step energy (price units).
CHANGE_PENALTY = 0.002
# Reasons: a peak is a price at least this much (relative) above now ...
PEAK_RISE = 0.10
# ... starting within this long from now.
PEAK_LOOKAHEAD = timedelta(hours=6)
# Coasting: idle now and no higher price within this long from now.
COAST_WINDOW = timedelta(hours=3)
# Surrogate model without params (degrees F per kWh; kWh per step).
SURROGATE_A = 0.02
SURROGATE_C = 0.5
SURROGATE_MAX_KWH = 1.0
SURROGATE_MARGIN_F = 1.5

# min_gap must be below this (degrees F, converted to the unit).
MAX_MIN_GAP_F = 10.0

# Costs within this of the best count as equal (then the first action wins).
_TIE = 1e-9
# Temperature comparisons allow this much floating-point slack.
_EPS = 1e-9
_PARAM_FIELDS = ("c_cool", "c_heat", "max_cool_kwh", "max_heat_kwh")
_IDLE, _COOL, _HEAT = 0, 1, 2


@dataclass(frozen=True, slots=True)
class _Input:
    """A validated PlanInput, as plain floats and numpy arrays."""

    start: datetime
    tz: tzinfo
    t_in: float
    params: ThermalParams | None
    t_out: np.ndarray
    prices: np.ndarray
    lo: np.ndarray  # limits[k].min_temp
    hi: np.ndarray  # limits[k].max_temp
    unit: str
    precondition_limit: float
    supports_range: bool
    min_gap: float
    step: timedelta
    prev_mode: str | None
    mass: float | None


@dataclass(frozen=True, slots=True)
class _Model:
    """The thermal model the plan uses, and its comfort margin."""

    a: float
    g: float
    c_cool: float
    c_heat: float
    max_cool_kwh: float
    max_heat_kwh: float
    margin: float
    b: float = 0.0  # pull toward the stored heat


# --- validation ---------------------------------------------------------------


def _length(value: Any, label: str) -> int:
    if isinstance(value, (str, bytes)):
        raise ValueError(f"{label} must be a list, got {describe(value)}")
    try:
        return len(value)
    except TypeError:
        raise ValueError(f"{label} must be a list, got {describe(value)}") from None


def _series(value: Any, label: str, n: int) -> np.ndarray:
    if _length(value, label) != n:
        raise ValueError(
            f"{label} must have {n} values (one per step), got {_length(value, label)}"
        )
    return np.array(
        [check_finite(v, f"{label}[{i}]") for i, v in enumerate(value)], dtype=float
    )


def _check_limits(value: Any, label: str) -> tuple[float, float]:
    if not isinstance(value, ComfortLimits):
        raise ValueError(f"{label} must be ComfortLimits, got {describe(value)}")
    lo = check_finite(value.min_temp, f"{label}.min_temp")
    hi = check_finite(value.max_temp, f"{label}.max_temp")
    if lo > hi:
        raise ValueError(
            f"{label}.min_temp ({fmt_value(lo)}) is above "
            f"{label}.max_temp ({fmt_value(hi)})"
        )
    return lo, hi


def _check_min_gap(value: Any, unit: str) -> float:
    gap = check_finite(value, "min_gap")
    if gap < 0:
        raise ValueError(f"min_gap must be at least 0, got {fmt_value(gap)}")
    limit = temp_delta(unit, MAX_MIN_GAP_F)
    if gap >= limit:
        raise ValueError(
            f"min_gap must be less than {fmt_value(limit)}, got {fmt_value(gap)}"
        )
    return gap


def _check_params(value: Any) -> ThermalParams | None:
    if value is None:
        return None
    if not isinstance(value, ThermalParams):
        raise ValueError(f"params must be ThermalParams or None, got {describe(value)}")
    for name in ("a", "g"):  # out-of-range values select the surrogate (_model)
        if not is_real_number(getattr(value, name)):
            raise ValueError(
                f"params.{name} must be a number, got {describe(getattr(value, name))}"
            )
    for name in _PARAM_FIELDS:
        number = check_finite(getattr(value, name), f"params.{name}")
        if name.startswith("max_") and number < 0:
            raise ValueError(
                f"params.{name} must be at least 0, got {fmt_value(number)}"
            )
    return value


def _check_input(inp: Any) -> _Input:
    if not isinstance(inp, PlanInput):
        raise ValueError(f"inp must be a PlanInput, got {describe(inp)}")
    tz = check_aware(inp.start, "start")
    t_in = check_finite(inp.t_in, "t_in")
    check_unit(inp.unit)
    pc = check_finite(inp.precondition_limit, "precondition_limit")
    supports_range = check_bool(inp.supports_range, "supports_range")
    min_gap = _check_min_gap(inp.min_gap, inp.unit)
    step = check_positive_timedelta(inp.step, "step")
    if step != STEP:
        raise ValueError(
            f"step must be {STEP} (the thermal model's step), got {describe(step)}"
        )
    prev = inp.prev_mode
    if prev is not None and not (isinstance(prev, str) and prev in HVAC_MODES):
        shown = prev if isinstance(prev, str) else describe(prev)
        raise ValueError(
            f"prev_mode must be cool, heat, heat_cool or None, got {shown}"
        )
    n = _length(inp.limits, "limits")
    if n < 1:
        raise ValueError("limits must hold at least one step")
    bounds = [_check_limits(lim, f"limits[{i}]") for i, lim in enumerate(inp.limits)]
    t_out = _series(inp.t_out, "t_out", n)
    prices = _series(inp.prices, "prices", n)
    params = _check_params(inp.params)
    mass = None if inp.mass is None else check_finite(inp.mass, "mass")
    return _Input(
        start=inp.start,
        tz=tz,
        t_in=t_in,
        params=params,
        t_out=t_out,
        prices=prices,
        lo=np.array([b[0] for b in bounds], dtype=float),
        hi=np.array([b[1] for b in bounds], dtype=float),
        unit=inp.unit,
        precondition_limit=pc,
        supports_range=supports_range,
        min_gap=min_gap,
        step=step,
        prev_mode=prev,
        mass=mass,
    )


# --- model, grid and rounding -------------------------------------------------


def _model(params: ThermalParams | None, unit: str) -> _Model:
    """The params, or the surrogate when they are missing or unusable.

    Unusable: a wrong-signed c_cool / c_heat (cooling would warm the house),
    `a` outside [0, 1) (the drift toward outdoors would be reversed or
    overshoot), or a non-finite `a` or `g`. The stored-heat pull `b` is
    dropped (0) unless it is positive and `a` + `b` stays below 1.
    """
    a = finite_float(params.a) if params is not None else None
    g = finite_float(params.g) if params is not None else None
    if (
        params is not None
        and a is not None
        and g is not None
        and 0 <= a < 1
        and params.c_cool < 0
        and params.c_heat > 0
    ):
        b = finite_float(params.b)
        return _Model(
            b=b if b is not None and b > 0 and a + b < 1 else 0.0,
            a=a,
            g=g,
            c_cool=float(params.c_cool),
            c_heat=float(params.c_heat),
            max_cool_kwh=float(params.max_cool_kwh),
            max_heat_kwh=float(params.max_heat_kwh),
            margin=margin_for(params, unit),
        )
    scale = 1.0 if unit == UNIT_F else 5 / 9
    return _Model(
        a=SURROGATE_A,
        g=0.0,
        c_cool=-SURROGATE_C * scale,
        c_heat=SURROGATE_C * scale,
        max_cool_kwh=SURROGATE_MAX_KWH,
        max_heat_kwh=SURROGATE_MAX_KWH,
        margin=temp_delta(unit, SURROGATE_MARGIN_F),
    )


def _round_g(x: float, res: float) -> float:
    """Nearest grid point (halves round up)."""
    return math.floor(x / res + 0.5) * res


def _floor_g(x: float, res: float) -> float:
    return math.floor(x / res + _EPS) * res


def _ceil_g(x: float, res: float) -> float:
    return math.ceil(x / res - _EPS) * res


def _grid(t_in: float, lo: np.ndarray, hi: np.ndarray, unit: str) -> np.ndarray:
    res = GRID_STEP[unit]
    pad = temp_delta(unit, GRID_PAD_F)
    reach = temp_delta(unit, GRID_REACH_F)
    bottom = float(lo.min()) - pad
    top = float(hi.max()) + pad
    bottom = min(bottom, max(t_in, bottom - reach))
    top = max(top, min(t_in, top + reach))
    first = _floor_g(bottom, res)
    count = round((_ceil_g(top, res) - first) / res) + 1
    if count > MAX_GRID_POINTS:
        raise ValueError(
            f"limits span too many degrees to plan: {fmt_value(lo.min())} to "
            f"{fmt_value(hi.max())}"
        )
    return first + np.arange(count) * res


# --- the dynamic program ------------------------------------------------------


def _actions(m: _Model) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(kind, e_cool, e_heat) of the nine actions: idle, then by kWh, cool first."""
    acts = [(0.0, _IDLE, 0.0, 0.0)]
    for f in ENERGY_FRACTIONS:
        acts.append((f * m.max_cool_kwh, _COOL, f * m.max_cool_kwh, 0.0))
        acts.append((f * m.max_heat_kwh, _HEAT, 0.0, f * m.max_heat_kwh))
    # Stable sort: equal kWh keeps idle first, then cool before heat.
    acts.sort(key=lambda act: (act[0], act[1]))
    kind = np.array([a[1] for a in acts])
    return kind, np.array([a[2] for a in acts]), np.array([a[3] for a in acts])


def _state_limits(c: _Input) -> tuple[np.ndarray, np.ndarray]:
    """(lower, upper) comfort limits every state j = 0..N is checked against.

    State 0 (`t_in`): limits[0]. State j (1..N-1) is the boundary between
    steps j-1 and j, so it must satisfy both: the higher of their minimums
    and the lower of their maximums (or limits[j] alone if the two do not
    overlap). The final state N: limits[N-1].
    """
    n = c.lo.size
    lo = np.empty(n + 1)
    hi = np.empty(n + 1)
    lo[0], hi[0] = c.lo[0], c.hi[0]
    lo[n], hi[n] = c.lo[-1], c.hi[-1]
    if n > 1:
        both_lo = np.maximum(c.lo[:-1], c.lo[1:])
        both_hi = np.minimum(c.hi[:-1], c.hi[1:])
        overlap = both_lo <= both_hi
        lo[1:n] = np.where(overlap, both_lo, c.lo[1:])
        hi[1:n] = np.where(overlap, both_hi, c.hi[1:])
    return lo, hi


@dataclass(frozen=True, slots=True)
class _Solution:
    states: list[float]  # N + 1 states; state 0 is t_in itself
    actions: list[int]  # N action indices
    kind: np.ndarray  # per action: _IDLE, _COOL or _HEAT
    e_cool: np.ndarray  # per action: kWh
    e_heat: np.ndarray
    cool_floor: float  # the pre-conditioning bound on state 1 (-inf: none)
    heat_ceiling: float  # (inf: none)


class _Problem:
    """The arrays one plan's dynamic program and rollout share.

    `bounded` False drops the pre-conditioning bound (the I1 re-solve).
    """

    # stage() reads the stored heat from its argument, so that the program
    # can use a fixed path and the rollout the temperatures it reaches.

    def __init__(self, c: _Input, m: _Model, grid: np.ndarray, bounded: bool) -> None:
        self.c, self.m, self.grid = c, m, grid
        self.res = GRID_STEP[c.unit]
        self.kind, self.e_cool, self.e_heat = _actions(m)
        signed = self.e_heat - self.e_cool
        self.energy = self.e_cool + self.e_heat
        # change[prev, act]: the change penalty between two actions.
        self.change = CHANGE_PENALTY * np.abs(signed[None, :] - signed[:, None])
        # Limits and margin band of every state j = 0..N.
        lo, hi = _state_limits(c)
        narrow = hi - lo < 2 * m.margin
        band_lo = np.where(narrow, lo, lo + m.margin)
        band_hi = np.where(narrow, hi, hi - m.margin)
        self.bounds = (lo, hi, band_lo, band_hi)
        # Pre-conditioning bound of every state j (see the module docstring).
        pc = c.precondition_limit
        room_cool = max(self.res, ENERGY_FRACTIONS[0] * m.max_cool_kwh * -m.c_cool)
        room_heat = max(self.res, ENERGY_FRACTIONS[0] * m.max_heat_kwh * m.c_heat)
        self.cool_floor = np.minimum(pc, band_hi - room_cool)
        self.heat_ceiling = np.maximum(pc, band_lo + room_heat)
        if not bounded:
            self.cool_floor = np.full(lo.size, -np.inf)
            self.heat_ceiling = np.full(lo.size, np.inf)

    def stage(
        self, k: int, t: np.ndarray, mass: float | None
    ) -> tuple[np.ndarray, np.ndarray]:
        """(next temperature, stage cost) of step k from temperatures `t`.

        `t` has shape (..., 1) and the results (..., actions): the energy
        cost plus the comfort penalty of the temperature step k ends in, or
        inf where the action is blocked: by the pre-conditioning bound, or
        by the no-dip rule (a cooling action may not end below its state's
        lower check limit, nor a heating action above its upper check
        limit).
        """
        m, c = self.m, self.c
        t_next = predict_step(m, t, c.t_out[k], self.e_cool, self.e_heat, mass)
        j = k + 1
        lo, hi, band_lo, band_hi = (b[j] for b in self.bounds)
        outside = np.maximum(lo - t_next, 0) + np.maximum(t_next - hi, 0)
        in_margin = np.maximum(band_lo - t_next, 0) + np.maximum(t_next - band_hi, 0)
        cost = (
            self.energy * c.prices[k]
            + OUTSIDE_PENALTY * outside
            + MARGIN_PENALTY * in_margin
        )
        # No voluntary dip: cooling never ends below the state's minimum and
        # heating never above its maximum (in both the bounded and relaxed
        # solves), on top of the pre-conditioning bound.
        cool_floor = max(self.cool_floor[j], lo)
        heat_ceiling = min(self.heat_ceiling[j], hi)
        blocked = ((self.kind == _COOL) & (t_next < cool_floor - _EPS)) | (
            (self.kind == _HEAT) & (t_next > heat_ceiling + _EPS)
        )
        return t_next, np.where(blocked, np.inf, cost)

    def lookup(self, value: np.ndarray, t: np.ndarray) -> np.ndarray:
        """value[g, act] interpolated linearly at temperatures t[..., act].

        Temperatures beyond the grid take the value at its edge.
        """
        grid = self.grid
        # minimum/maximum rather than np.clip, which costs much more per call.
        pos = (np.minimum(np.maximum(t, grid[0]), grid[-1]) - grid[0]) / self.res
        i0 = np.minimum(np.floor(pos).astype(np.intp), grid.size - 2)
        w = pos - i0
        cols = np.arange(value.shape[1])
        return (1 - w) * value[i0, cols] + w * value[i0 + 1, cols]

    def choose(self, total: np.ndarray) -> np.ndarray:
        """Index of the first action within _TIE of the best (last axis)."""
        best = total.min(axis=-1, keepdims=True)
        return np.argmax(total <= best + _TIE, axis=-1)


def _mass_path(mass: float, temps: list[float]) -> list[float]:
    """The stored heat at the start of every step, along the states `temps`."""
    path = [mass]
    for t in temps[1:-1]:
        path.append(next_mass(path[-1], t))
    return path


def _solve(c: _Input, m: _Model, grid: np.ndarray, bounded: bool) -> _Solution:
    """Plan with the stored heat, if the model has it.

    Making it a state of the program would multiply the cost, so the program
    uses a path computed beforehand: first holding the current temperature,
    then following the temperatures that first pass predicts.
    """
    mass = c.mass if m.b > 0 else None
    n = c.t_out.size
    p = _Problem(c, m, grid, bounded)
    if mass is None:
        return _pass(p, [None] * n, None)
    first = _pass(p, _mass_path(mass, [c.t_in] * (n + 1)), mass)
    return _pass(p, _mass_path(mass, first.states), mass)


def _pass(
    p: _Problem, path: list[float] | list[None], mass: float | None
) -> _Solution:
    """Backward pass over the grid, then a continuous rollout from t_in."""
    c, grid = p.c, p.grid
    n = c.t_out.size
    n_act = p.kind.size
    # values[k][g, prev]: the best cost from step k on, from grid point g.
    values = [np.zeros((grid.size, n_act))] * (n + 1)
    for k in range(n - 1, -1, -1):
        t_next, cost = p.stage(k, grid[:, None], path[k])  # (G, act)
        q = cost + p.lookup(values[k + 1], t_next)
        total = q[:, None, :] + p.change[None, :, :]  # (G, prev, act)
        choice = p.choose(total)
        values[k] = np.take_along_axis(total, choice[..., None], axis=2)[..., 0]

    t = c.t_in
    prev = 0  # idle: the energy before step 0 counts as 0
    states = [t]
    actions = []
    for k in range(n):
        t_next, cost = p.stage(k, np.array([t]), mass)
        total = cost + p.lookup(values[k + 1], t_next) + p.change[prev]
        a = int(p.choose(total))
        if mass is not None:
            mass = next_mass(mass, float(t_next[a]))
        t = float(t_next[a])
        prev = a
        actions.append(a)
        states.append(t)
    return _Solution(
        states,
        actions,
        p.kind,
        p.e_cool,
        p.e_heat,
        float(p.cool_floor[1]),
        float(p.heat_ceiling[1]),
    )


# --- plan ---------------------------------------------------------------------


def plan_zone(inp: PlanInput) -> Plan:
    """Plan one zone's HVAC for the steps of `inp` (see the module docstring).

    Raises ValueError for invalid input.
    """
    c = _check_input(inp)
    n = c.t_out.size
    m = _model(c.params, c.unit)
    grid = _grid(c.t_in, c.lo, c.hi, c.unit)
    lo, hi = _state_limits(c)
    sol = _solve(c, m, grid, bounded=True)
    feasible = _feasible(sol.states, lo, hi)
    if not feasible:
        # Comfort wins: the pre-conditioning bound may be what fails it.
        relaxed = _solve(c, m, grid, bounded=False)
        relaxed_ok = _feasible(relaxed.states, lo, hi)
        if relaxed_ok or _excursion(relaxed.states, lo, hi) < _excursion(
            sol.states, lo, hi
        ):
            sol, feasible = relaxed, relaxed_ok
    kind, e_cool, e_heat = sol.kind, sol.e_cool, sol.e_heat
    times = _times(c, n)

    steps = [
        PlanStep(
            t=times[k],
            low=float(c.lo[k]),
            high=float(c.hi[k]),
            t_pred=sol.states[k],
            price=float(c.prices[k]),
            e_cool=float(e_cool[a]),
            e_heat=float(e_heat[a]),
        )
        for k, a in enumerate(sol.actions)
    ]
    kinds = [int(kind[a]) for a in sol.actions]
    low, high = _band(c, m, sol, lo[1], hi[1])
    return Plan(
        steps=steps,
        low=low,
        high=high,
        hvac_mode=_mode(c, kinds),
        reason=_reason(c, kinds[0], times, lo[1], hi[1]),
        cost=float(sum(s.e_cool * s.price + s.e_heat * s.price for s in steps)),
        feasible=feasible,
        margin=m.margin,
    )


def _times(c: _Input, n: int) -> list[datetime]:
    """Step starts: absolute (DST-safe) times shown in `start`'s zone."""
    start_utc = c.start.astimezone(UTC)
    return [(start_utc + k * c.step).astimezone(c.tz) for k in range(n)]


def _inside(t: float, lo: float, hi: float) -> bool:
    return lo - _EPS <= t <= hi + _EPS


def _feasible(states: list[float], lo: np.ndarray, hi: np.ndarray) -> bool:
    """False when comfort is at risk (`lo` / `hi`: see `_state_limits`).

    That is: some state j >= 1 lies outside its limits although state j-1
    was inside those same limits (a capacity failure, not a recovery from
    outside them or a step up of the limits), or the final state lies
    outside limits[N-1].
    """
    for j in range(1, len(states)):
        if not _inside(states[j], lo[j], hi[j]) and _inside(states[j - 1], lo[j], hi[j]):
            return False
    return _inside(states[-1], lo[-1], hi[-1])


def _excursion(states: list[float], lo: np.ndarray, hi: np.ndarray) -> float:
    """Total degrees states 1..N lie outside their limits."""
    t = np.array(states[1:])
    return float(np.sum(np.maximum(lo[1:] - t, 0) + np.maximum(t - hi[1:], 0)))


def _band(
    c: _Input, m: _Model, sol: _Solution, lo: float, hi: float
) -> tuple[float, float]:
    """The thermostat band for step 0, on the grid and inside `lo` / `hi`.

    `lo` / `hi` are the limits state 1 is checked against (see
    `_state_limits`), so the band agrees with what the plan holds itself to.

    Cooling: high is the predicted state 1 (`t_next`) and low the comfort
    minimum. Heating: low is the predicted state 1 and high the comfort
    maximum. Idle: the margin band (the limits, when narrower than twice the
    margin), rounded inward. Every value is then kept within the limits as
    the grid reaches them (the limits themselves when they are narrower than
    one grid step). Where the pre-conditioning bound applied, a cooling high
    never rounds below it and a heating low never above it. With a range
    thermostat a band narrower than `min_gap` is then widened within the
    limits (see `_open_gap`) and, if the limits themselves are narrower than
    `min_gap`, about its midpoint past them (see `_widen`); a single setpoint
    has no gap to keep.
    """
    res = GRID_STEP[c.unit]
    kind = int(sol.kind[sol.actions[0]])
    t_next = sol.states[1]
    lo, hi = float(lo), float(hi)
    g_lo, g_hi = _ceil_g(lo, res), _floor_g(hi, res)
    if g_lo > g_hi:  # limits narrower than one grid step: use them as they are
        g_lo, g_hi = lo, hi

    def clamp(x: float) -> float:
        return min(max(x, g_lo), g_hi)

    if kind == _COOL:
        high = _round_g(t_next, res)
        if high < sol.cool_floor - _EPS:  # rounded past the bound: round toward it
            high = _ceil_g(sol.cool_floor, res)
        low, high = g_lo, clamp(high)
    elif kind == _HEAT:
        low = _round_g(t_next, res)
        if low > sol.heat_ceiling + _EPS:
            low = _floor_g(sol.heat_ceiling, res)
        low, high = clamp(low), g_hi
    else:
        if hi - lo < 2 * m.margin:
            b_lo, b_hi = lo, hi
        else:
            b_lo, b_hi = lo + m.margin, hi - m.margin
        low, high = _ceil_g(b_lo, res), _floor_g(b_hi, res)
        if low > high:
            low = high = _round_g((b_lo + b_hi) / 2, res)
        low, high = clamp(low), clamp(high)
    if c.supports_range:
        low, high = _open_gap(low, high, kind, g_lo, g_hi, c.min_gap, res)
        low, high = _widen(low, high, c.min_gap, res)
    return low, high


def _widen(low: float, high: float, gap: float, res: float) -> tuple[float, float]:
    """[low, high] widened about its midpoint to at least `gap`, if narrower.

    The ends round outward onto the grid (`res` apart). This is the last
    resort for limits narrower than `gap`: a range thermostat refuses a band
    narrower than its minimum gap, so the band may then pass the limits.
    """
    if high - low >= gap - _EPS:
        return low, high
    mid = (low + high) / 2
    return _floor_g(mid - gap / 2, res), _ceil_g(mid + gap / 2, res)


def _open_gap(
    low: float, high: float, kind: int, g_lo: float, g_hi: float, gap: float, res: float
) -> tuple[float, float]:
    """Widen [low, high] to at least `gap`, staying within [g_lo, g_hi].

    Cooling moves the inactive end (low) down first and heating moves high up
    first; whatever that end cannot move without crossing its limit moves the
    active end instead. Idle moves both ends by half. Moved ends round
    outward onto the grid. If the limits themselves are narrower than `gap`,
    the band stops at the limits.
    """
    need = gap - (high - low)
    if need <= _EPS:
        return low, high
    if kind == _COOL:
        move = min(need, max(low - g_lo, 0.0))
        low, high = low - move, high + (need - move)
    elif kind == _HEAT:
        move = min(need, max(g_hi - high, 0.0))
        low, high = low - (need - move), high + move
    else:
        low, high = low - need / 2, high + need / 2
        if low < g_lo:
            low, high = g_lo, high + (g_lo - low)
        if high > g_hi:
            low, high = low - (high - g_hi), g_hi
    return max(_floor_g(low, res), g_lo), min(_ceil_g(high, res), g_hi)


def _mode(c: _Input, kinds: list[int]) -> str:
    """The HVAC mode: "heat_cool" for a range thermostat.

    A single setpoint follows step 0's action; when idle it keeps
    `prev_mode` ("cool" or "heat"), else takes the kind of the next planned
    non-idle action, else cools when `t_in` is at or above the middle of
    limits[0] and heats below it.
    """
    if c.supports_range:
        return MODE_HEAT_COOL
    if kinds[0] == _COOL:
        return MODE_COOL
    if kinds[0] == _HEAT:
        return MODE_HEAT
    if c.prev_mode in (MODE_COOL, MODE_HEAT):
        return c.prev_mode
    for kind in kinds:
        if kind != _IDLE:
            return MODE_COOL if kind == _COOL else MODE_HEAT
    return MODE_COOL if c.t_in >= (c.lo[0] + c.hi[0]) / 2 else MODE_HEAT


def _reason(
    c: _Input, kind: int, times: list[datetime], lo1: float, hi1: float
) -> str:
    """Why the plan does what it does now: the first rule that matches.

    1. "recovering to comfort range": `t_in` is outside limits[0], or outside
       the limits state 1 must meet (`lo1` / `hi1`, see `_state_limits`), as
       when the next step raises the minimum above `t_in`.
    2. "pre-cooling before HH:MM peak" / "pre-heating before HH:MM peak":
       cooling / heating now, and a step starting within the next 6 hours
       costs at least 10% more than now (and more than now, which matters
       for prices <= 0); HH:MM is the first such step's start.
    3. "coasting through high price until HH:MM": idle now, no step starting
       within the next 3 hours costs more than now, and a later step costs
       less; HH:MM is the first such step's start.
    4. "holding comfort range".
    Times are wall-clock times in `start`'s zone. Plain ASCII.
    """
    if not _inside(c.t_in, c.lo[0], c.hi[0]) or not _inside(c.t_in, lo1, hi1):
        return REASON_RECOVERING
    prices = c.prices
    now = float(prices[0])
    if kind != _IDLE:
        rise = now + PEAK_RISE * abs(now)
        for k in range(1, prices.size):
            if k * c.step >= PEAK_LOOKAHEAD:
                break
            if prices[k] > now and prices[k] >= rise:
                verb = "pre-cooling" if kind == _COOL else "pre-heating"
                return f"{verb} before {times[k]:%H:%M} peak"
    else:
        ahead = [k for k in range(prices.size) if k * c.step < COAST_WINDOW]
        if now >= float(prices[ahead].max()):
            for k in range(1, prices.size):
                if prices[k] < now:
                    return f"coasting through high price until {times[k]:%H:%M}"
    return REASON_HOLDING


# --- fallback -----------------------------------------------------------------


def safe_band(
    limits: ComfortLimits, supports_range: bool, t_in: float, min_gap: float, unit: str
) -> tuple[str, float, float]:
    """A model-free band for when no plan can be made: (mode, low, high).

    The limits shrunk by d = min(1.5 F, (max - min - min_gap) / 2) at each end
    (never below 0), so the band keeps `min_gap` when the limits allow it. A
    range thermostat gets "heat_cool"; when its limits are narrower than
    `min_gap`, the band is widened about their midpoint to `min_gap`, ends
    rounded outward onto the grid (0.5 F / 0.25 C), and so passes the limits.
    A single-setpoint thermostat gets "cool" when `t_in` is at or above the
    middle of the limits and "heat" below it, with the same low and high
    (never widened: it has no gap). Raises ValueError for invalid input.
    """
    lo, hi = _check_limits(limits, "limits")
    supports_range = check_bool(supports_range, "supports_range")
    t_in = check_finite(t_in, "t_in")
    check_unit(unit)
    gap = _check_min_gap(min_gap, unit)
    d = min(temp_delta(unit, SURROGATE_MARGIN_F), max(0.0, (hi - lo - gap) / 2))
    low, high = lo + d, hi - d
    if supports_range:
        return MODE_HEAT_COOL, *_widen(low, high, gap, GRID_STEP[unit])
    mode = MODE_COOL if t_in >= (lo + hi) / 2 else MODE_HEAT
    return mode, low, high

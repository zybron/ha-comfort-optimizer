"""Learned first-order thermal model of one zone.

Per 15-minute step k:

    T_in[k+1] = T_in[k] + a*(T_out[k] - T_in[k]) + g
                + c_cool*E_cool[k] + c_heat*E_heat[k]

`a` is how fast the house drifts toward the outdoor temperature, `g` is the
steady gain per step (sun, people, appliances), and `c_cool` / `c_heat` are
degrees per kWh of cooling / heating energy. Temperatures are in the home's
unit.

Samples hold step AVERAGES of the temperatures (see `samples.resample`), so
the change from one step's average to the next is driven by the second half
of step k and the first half of step k+1. The drivers of the transition from
k to k+1 are therefore interval-centred: T_out[k] and E_*[k] above stand for
the means of the two steps' values, (x[k] + x[k+1]) / 2, while T_in[k] stays
step k's average. Fitting on the steps' own drivers instead would attribute
half of every effect to the wrong step and roughly halve `a` and `c_*`. A
planner looking ahead passes each step's own planned energy and outdoor
temperature to `predict_step`.

The fit is ordinary least squares on consecutive sample pairs. Its quality is
the 4-hour-ahead (16-step) indoor temperature RMSE over the last 7 days of
data, found by rolling the model forward from real starting temperatures with
the real (centred) outdoor temperatures and energies (`rollout_rmse`). The
planner turns that error into its comfort safety margin (`margin_for`).

Samples are usable when `t` is a time-zone-aware datetime and `t_in`, `t_out`,
`e_cool` and `e_heat` are all finite real numbers; other samples are skipped.
Samples may be in any order. Two samples are consecutive only when their times
are exactly one step (15 minutes) apart, so gaps and skipped samples break
pairs and rollout windows instead of being bridged.

Standard library and numpy only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import numpy as np

from .comfort import temp_delta
from .types import Sample, ThermalParams
from .validation import (
    _US,
    UNIT_F,
    check_aware,
    check_positive_int,
    check_unit,
    finite_float,
    is_aware,
)

STEP = timedelta(minutes=15)
# How slowly the stored heat (walls, floor, furniture) follows the room.
MASS_TAU = timedelta(hours=12)
# Fewer usable pairs than this (2 days) and there is no model.
MIN_PAIRS = 192
# Fewer usable pairs than this (7 days) and the model is low-confidence.
CONFIDENT_PAIRS = 672
# A mode (cooling or heating) seen in fewer pairs than this counts as missing.
MIN_MODE_PAIRS = 16
# Quality: the 4-hour-ahead error over the last 7 days.
DEFAULT_HORIZON_STEPS = 16
DEFAULT_QUALITY_DAYS = 7
# A rollout RMSE above this (degrees F, converted to the home's unit) is low-confidence.
RMSE_LIMIT_F = 1.5
# Comfort margin: 1.5 times the RMSE, kept within these bounds (degrees F).
MARGIN_RMSE_FACTOR = 1.5
MARGIN_MIN_F = 0.5
MARGIN_MAX_F = 1.5
MAX_ENERGY_PERCENTILE = 95
# Coefficients used when the house never cooled or heated at all in the data.
PLACEHOLDER_C_COOL = -1.0
PLACEHOLDER_C_HEAT = 1.0

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_STEP_US = STEP // _US
_DAY_US = timedelta(days=1) // _US
# The sample attributes the thermal model uses, in `_Series` order.
_FIELDS = ("t_in", "t_out", "e_cool", "e_heat")


def _centred(values: np.ndarray) -> np.ndarray:
    """Mean of each value and the next: the driver between two step averages."""
    return (values[:-1] + values[1:]) / 2


@dataclass(frozen=True, slots=True)
class _Series:
    """Usable samples sorted by time, as parallel arrays.

    The `*_c` arrays have one entry per transition k -> k+1 (length n - 1),
    holding the interval-centred drivers; they only mean something where
    `links` is True.
    """

    t_us: np.ndarray  # int64 microseconds since the Unix epoch
    t_in: np.ndarray
    t_out: np.ndarray
    e_cool: np.ndarray
    e_heat: np.ndarray
    links: np.ndarray  # links[k]: samples k and k+1 are exactly one step apart
    t_out_c: np.ndarray
    e_cool_c: np.ndarray
    e_heat_c: np.ndarray
    mass: np.ndarray  # stored heat at every sample


def _usable(
    samples: Sequence[Sample], fields: tuple[str, ...]
) -> tuple[np.ndarray, np.ndarray]:
    """Times and values of the usable samples, sorted by time.

    A sample is usable when `t` is a time-zone-aware datetime and every
    attribute named in `fields` is a finite real number. Returns the times as
    int64 microseconds since the Unix epoch (length n) and the values as a
    float array of shape (len(fields), n), one row per field. The sort is
    stable, so samples with the same time keep their order (and, being zero
    apart, are never linked).
    """
    rows: list[tuple[int, ...]] = []
    for s in samples:
        t = s.t
        if not isinstance(t, datetime) or not is_aware(t):
            continue
        values = [finite_float(getattr(s, name)) for name in fields]
        if None in values:
            continue
        rows.append(((t - _EPOCH) // _US, *values))
    rows.sort(key=lambda row: row[0])
    times = np.array([row[0] for row in rows], dtype=np.int64)
    values = np.array([row[1:] for row in rows], dtype=float).reshape(-1, len(fields))
    return times, values.T


def _links(t_us: np.ndarray) -> np.ndarray:
    """links[k]: samples k and k+1 are exactly one step apart."""
    return np.diff(t_us) == _STEP_US


def _window_starts(t_us: np.ndarray, links: np.ndarray, horizon: int, days: int) -> np.ndarray:
    """Start indices of the rollout windows.

    A window is `horizon` + 1 samples joined by `horizon` True `links` (one
    per transition), starting no more than `days` days before the latest
    sample. Windows may overlap. Empty when there is none.
    """
    n = t_us.size
    if n < horizon + 1:
        return np.zeros(0, dtype=np.int64)
    # breaks[i] = number of broken links before sample i, so the window
    # starting at i is unbroken when breaks[i + horizon] == breaks[i].
    breaks = np.concatenate(([0], np.cumsum(~links)))
    first = np.arange(n - horizon)
    unbroken = breaks[first + horizon] == breaks[first]
    # Clamped in Python so a huge `days` cannot overflow int64.
    cutoff = max(int(t_us[-1]) - days * _DAY_US, int(t_us[0]))
    recent = t_us[first] >= cutoff
    return first[unbroken & recent]


def _rmse(err: np.ndarray) -> float:
    """Root mean square of `err` (not empty); inf if it is not finite."""
    with np.errstate(over="ignore", invalid="ignore"):
        rmse = float(np.sqrt(np.mean(err * err)))
    return rmse if math.isfinite(rmse) else math.inf


def _lstsq(x: np.ndarray, y: np.ndarray) -> tuple[list[float], int] | None:
    """Least-squares coefficients (as floats) and the rank of `x`.

    None when the solver fails or gives a non-finite coefficient.
    """
    try:
        coef, _, rank, _ = np.linalg.lstsq(x, y, rcond=None)
    except np.linalg.LinAlgError:
        return None
    if not np.all(np.isfinite(coef)):
        return None
    return [float(c) for c in coef], int(rank)


def _series(samples: Sequence[Sample]) -> _Series:
    times, (t_in, t_out, e_cool, e_heat) = _usable(samples, _FIELDS)
    return _Series(
        t_us=times,
        t_in=t_in,
        t_out=t_out,
        e_cool=e_cool,
        e_heat=e_heat,
        links=_links(times),
        t_out_c=_centred(t_out),
        e_cool_c=_centred(e_cool),
        e_heat_c=_centred(e_heat),
        mass=_masses(times, t_in),
    )


def next_mass(mass: float, t_in: float) -> float:
    """Stored-heat temperature one step later, given that step's indoor one."""
    return mass + (STEP / MASS_TAU) * (t_in - mass)


def _masses(t_us: np.ndarray, t_in: np.ndarray) -> np.ndarray:
    """Stored-heat temperature at every sample (sorted by time).

    It starts at the first reading and follows the measured indoor
    temperature: by `next_mass` one step apart, and by 1 - exp(-d / tau)
    across a longer gap d.
    """
    out = t_in.copy()
    tau_us = MASS_TAU // _US
    for i in range(1, out.size):
        gap = int(t_us[i] - t_us[i - 1])
        weight = STEP / MASS_TAU if gap == _STEP_US else -math.expm1(-gap / tau_us)
        out[i] = out[i - 1] + weight * (t_in[i] - out[i - 1])
    return out


def stored_heat(samples: Sequence[Sample]) -> float | None:
    """Stored-heat temperature after the latest usable sample; None if none."""
    times, values = _usable(samples, _FIELDS)
    if times.size == 0:
        return None
    return float(_masses(times, values[0])[-1])


def predict_step(
    p: ThermalParams,
    t_in: float,
    t_out: float,
    e_cool: float,
    e_heat: float,
    mass: float | None = None,
) -> float:
    """Average indoor temperature of the next step.

    `t_in` is this step's average indoor temperature; `t_out`, `e_cool` and
    `e_heat` are the drivers between this step and the next (see the module
    docstring). A planner passes the step's own planned energy and outdoor
    temperature. With `mass` (the stored-heat temperature) the house is also
    pulled toward it by `p.b`. Works elementwise on numpy arrays too.
    """
    t_next = t_in + p.a * (t_out - t_in) + p.g + p.c_cool * e_cool + p.c_heat * e_heat
    if mass is None:
        return t_next
    return t_next + p.b * (mass - t_in)


def _p95(energy: np.ndarray) -> float:
    used = energy[energy > 0]
    if used.size == 0:
        return 0.0
    return float(np.percentile(used, MAX_ENERGY_PERCENTILE))


def fit_thermal(
    samples: Sequence[Sample],
    now: datetime,
    *,
    unit: str = UNIT_F,
    use_stored_heat: bool = True,
) -> ThermalParams | None:
    """Fit the thermal model to `samples`; None if there is too little data.

    Regresses each pair's change in average indoor temperature on the pair's
    interval-centred drivers (see the module docstring). `fitted_at` is `now`,
    which must be time-zone aware. With `use_stored_heat` False the stored
    heat is not tried (`b` stays 0). `unit` is the home's temperature unit, used
    for the RMSE limit. `rmse` is the rollout error from `rollout_rmse` with
    its defaults, and `n_samples` the number of pairs the fit used.

    A mode is missing when fewer than 16 pairs have centred energy > 0 for it.
    A missing mode's term is left out of the fit, and so are the few pairs
    that did use it (they would otherwise show as unexplained jumps). Its
    coefficient is then the magnitude of the other mode's, with the right sign,
    and its maximum energy equals the other mode's. If both modes are missing,
    `c_cool` and `c_heat` are the placeholders -1.0 and 1.0 and both maximum
    energies are 0.0. The maximum energies are the 95th percentile of the
    steps' own (not centred) non-zero energies over all usable samples.

    Returns None with fewer than 192 pairs used (2 days of 15-minute steps).
    `low_confidence` is True when any of these holds: fewer than 672 pairs
    used (7 days); a missing mode; `c_cool` >= 0 or `c_heat` <= 0 (physically
    wrong; the fitted values are kept as they are); the fit is rank-deficient
    (some coefficients cannot be told apart, such as energy that never
    varies); no complete rollout window (`rmse` is None); or `rmse` above
    1.5 degrees F (converted to `unit`).
    """
    check_unit(unit)
    check_aware(now, "now")
    series = _series(samples)
    links = series.links
    cool_pairs = links & (series.e_cool_c > 0)
    heat_pairs = links & (series.e_heat_c > 0)
    cooled = int(np.count_nonzero(cool_pairs)) >= MIN_MODE_PAIRS
    heated = int(np.count_nonzero(heat_pairs)) >= MIN_MODE_PAIRS
    used = links.copy()
    if not cooled:
        used &= ~cool_pairs
    if not heated:
        used &= ~heat_pairs
    pairs = np.nonzero(used)[0]
    n_pairs = int(pairs.size)
    if n_pairs < MIN_PAIRS:
        return None

    t_in = series.t_in[pairs]
    columns = [series.t_out_c[pairs] - t_in, np.ones(n_pairs)]
    if cooled:
        columns.append(series.e_cool_c[pairs])
    if heated:
        columns.append(series.e_heat_c[pairs])
    x = np.column_stack(columns)
    y = series.t_in[pairs + 1] - t_in
    fit = _lstsq(x, y)
    if fit is None:
        return None
    coefs, rank = fit
    low = n_pairs < CONFIDENT_PAIRS or rank < x.shape[1]

    a, g = coefs[0], coefs[1]
    max_cool = _p95(series.e_cool)
    max_heat = _p95(series.e_heat)
    if cooled and heated:
        c_cool, c_heat = coefs[2], coefs[3]
    elif cooled:
        c_cool = coefs[2]
        c_heat = abs(c_cool)
        max_heat = max_cool
        low = True
    elif heated:
        c_heat = coefs[2]
        c_cool = -abs(c_heat)
        max_cool = max_heat
        low = True
    else:
        c_cool, c_heat = PLACEHOLDER_C_COOL, PLACEHOLDER_C_HEAT
        max_cool = max_heat = 0.0
        low = True
    params = ThermalParams(
        a=a,
        g=g,
        c_cool=c_cool,
        c_heat=c_heat,
        max_cool_kwh=max_cool,
        max_heat_kwh=max_heat,
        rmse=None,
        n_samples=n_pairs,
        low_confidence=low,
        fitted_at=now,
    )
    rmse = _rollout_rmse(params, series, DEFAULT_HORIZON_STEPS, DEFAULT_QUALITY_DAYS)
    params = replace(params, rmse=rmse, rmse_simple=rmse)
    stored = (
        _fit_stored_heat(params, series, pairs, x, y, cooled, heated)
        if use_stored_heat
        else None
    )
    if stored is not None:
        params = stored
    low = (
        params.low_confidence
        or params.c_cool >= 0
        or params.c_heat <= 0
        or params.rmse is None
        or params.rmse > temp_delta(unit, RMSE_LIMIT_F)
    )
    return replace(params, low_confidence=low)


def _fit_stored_heat(
    simple: ThermalParams,
    series: _Series,
    pairs: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    cooled: bool,
    heated: bool,
) -> ThermalParams | None:
    """`simple` refitted with the stored-heat term, if that is at least as good.

    None (keep `simple`) unless the term's coefficient is positive, the two
    pulls together stay below 1 per step, and the error is not higher.
    """
    if simple.rmse is None:
        return None
    extra = series.mass[pairs] - series.t_in[pairs]
    wide = np.column_stack([x, extra])
    fit = _lstsq(wide, y)
    if fit is None:
        return None
    coefs, rank = fit
    a, g, b = coefs[0], coefs[1], coefs[-1]
    if rank < wide.shape[1] or not b > 0 or not a + b < 1:
        return None
    energy = dict(zip((["cool"] if cooled else []) + (["heat"] if heated else []), coefs[2:-1]))
    c_cool = energy["cool"] if cooled else (-abs(energy["heat"]) if heated else simple.c_cool)
    c_heat = energy["heat"] if heated else (abs(energy["cool"]) if cooled else simple.c_heat)
    params = replace(simple, a=a, g=g, b=b, c_cool=c_cool, c_heat=c_heat)
    rmse = _rollout_rmse(params, series, DEFAULT_HORIZON_STEPS, DEFAULT_QUALITY_DAYS)
    if rmse is None or rmse > simple.rmse:
        return None
    return replace(params, rmse=rmse)


def rollout_rmse(
    p: ThermalParams,
    samples: Sequence[Sample],
    horizon_steps: int = DEFAULT_HORIZON_STEPS,
    days: int = DEFAULT_QUALITY_DAYS,
) -> float | None:
    """RMSE of the `horizon_steps`-ahead indoor temperature over recent windows.

    A window is `horizon_steps` + 1 consecutive usable samples, each exactly
    one step after the last, starting no more than `days` days before the
    latest usable sample. From the window's first real indoor temperature the
    model steps forward with `predict_step`, using the real interval-centred
    outdoor temperatures and energies of each transition (all inside the
    window); the window's error is the prediction minus the real indoor
    temperature at the end of the window. Every such window counts (they
    overlap).

    Returns None when there is no complete window (unlike the plan's
    `-> float`, so that `ThermalParams.rmse` can say "unknown"), and inf if
    the model diverges. `horizon_steps` and `days` must be positive integers.
    """
    horizon = check_positive_int(horizon_steps, "horizon_steps")
    span = check_positive_int(days, "days")
    return _rollout_rmse(p, _series(samples), horizon, span)


def _rollout_rmse(p: ThermalParams, series: _Series, horizon: int, days: int) -> float | None:
    starts = _window_starts(series.t_us, series.links, horizon, days)
    if starts.size == 0:
        return None
    x = series.t_in[starts]
    # The stored heat starts from measurements and then follows the forecast.
    mass = series.mass[starts]
    with np.errstate(over="ignore", invalid="ignore"):
        for j in range(horizon):
            k = starts + j
            x = predict_step(
                p, x, series.t_out_c[k], series.e_cool_c[k], series.e_heat_c[k], mass
            )
            mass = next_mass(mass, x)
        err = x - series.t_in[starts + horizon]
    return _rmse(err)


def margin_for(p: ThermalParams | None, unit: str) -> float:
    """Comfort safety margin for the planner, in `unit`.

    The full 1.5 degrees F (converted to `unit`) when there is no model, it is
    low-confidence, or its error is unknown (None or nan). Otherwise 1.5
    times the rollout RMSE (already in the home's unit), kept within
    0.5-1.5 degrees F.
    """
    check_unit(unit)
    high = temp_delta(unit, MARGIN_MAX_F)
    if p is None or p.low_confidence or p.rmse is None or math.isnan(p.rmse):
        return high
    low = temp_delta(unit, MARGIN_MIN_F)
    return min(max(MARGIN_RMSE_FACTOR * p.rmse, low), high)

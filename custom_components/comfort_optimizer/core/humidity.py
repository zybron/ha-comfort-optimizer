"""Learned indoor humidity model of one zone, and the dehumidify decision rules.

Per 15-minute step k:

    RH[k+1] = RH[k] + k_out*(rh_at(T_in[k], Dew_out[k]) - RH[k])
              + k_cool*E_cool[k] + k_dehum*E_dehum[k]

`rh_at(T_in, Dew_out)` is the relative humidity outdoor air would have at the
indoor temperature, so `k_out` is how fast indoor humidity drifts toward it
(air exchange). `k_cool` and `k_dehum` are %RH per kWh of cooling and
dehumidifier energy (normally < 0: both remove moisture). RH is in percent;
temperatures and dew points are in the home's unit.

As in the thermal model (see `model`), samples hold step averages, so the
drivers of the transition from k to k+1 are interval-centred: T_in[k],
Dew_out[k] and E_*[k] above stand for the means of the two steps' values,
(x[k] + x[k+1]) / 2, and the target humidity is `rh_at` of the centred indoor
temperature and dew point. RH[k] stays step k's average. A planner looking
ahead passes each step's own planned values to `predict_rh`.

The fit is ordinary least squares, without an intercept, on consecutive sample
pairs. Its quality is the 4-hour-ahead (16-step) indoor RH RMSE over the last
7 days of data, found by rolling the model forward from real starting RH with
the real (centred) drivers, exactly as `model.rollout_rmse` does for
temperature.

Samples are usable when `t` is a time-zone-aware datetime, `t_in`, `rh_in`,
`dew_out`, `e_cool` and `e_dehum` are all finite real numbers, and `rh_in` is
within 0-100; other samples are skipped (`t_out` and `e_heat` are not used).
Samples may be in any order. Two samples are consecutive only when their times
are exactly one step (15 minutes) apart. A pair whose centred indoor
temperature or dew point is outside the range `psychro.rh_at` accepts is
skipped too, and breaks rollout windows like a gap.

Standard library and numpy only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

import numpy as np

from .model import (
    DEFAULT_HORIZON_STEPS,
    DEFAULT_QUALITY_DAYS,
    MIN_MODE_PAIRS,
    MIN_PAIRS,
    _centred,
    _links,
    _lstsq,
    _rmse,
    _usable,
    _window_starts,
)
from .psychro import rh_at
from .types import ComfortSettings, HumidityParams, Sample
from .validation import (
    UNIT_F,
    check_aware,
    check_bool,
    check_finite,
    check_unit,
)

# The sample attributes the humidity model uses, in this order.
_FIELDS = ("t_in", "rh_in", "dew_out", "e_cool", "e_dehum")
# Above goal by more than this (%RH), the dehumidifier runs whatever the price.
DEHUM_URGENT_MARGIN = 5.0


@dataclass(frozen=True, slots=True)
class _Series:
    """Usable samples sorted by time, as parallel arrays.

    The `*_c` arrays and `target_c` have one entry per transition k -> k+1
    (length n - 1). `pairs[k]` is True when samples k and k+1 are exactly one
    step apart and `target_c[k]` is known; elsewhere the transition entries
    mean nothing (`target_c` is nan).
    """

    t_us: np.ndarray  # int64 microseconds since the Unix epoch
    rh: np.ndarray
    pairs: np.ndarray
    target_c: np.ndarray  # rh_at(centred t_in, centred dew_out)
    e_cool_c: np.ndarray
    e_dehum_c: np.ndarray


def _series(samples: Sequence[Sample], unit: str) -> _Series:
    times, (t_in, rh, dew_out, e_cool, e_dehum) = _usable(samples, _FIELDS)
    keep = (rh >= 0) & (rh <= 100)
    if not keep.all():
        times, t_in, rh, dew_out = times[keep], t_in[keep], rh[keep], dew_out[keep]
        e_cool, e_dehum = e_cool[keep], e_dehum[keep]
    links = _links(times)
    t_in_c = _centred(t_in)
    dew_c = _centred(dew_out)
    target = np.full(t_in_c.shape, np.nan)
    linked = np.nonzero(links)[0]
    # One scalar rh_at per pair keeps the psychrometrics in one place; about
    # 10 ms for 120 days. Out-of-range pairs stay nan and are skipped.
    for k, temp, dew in zip(
        linked.tolist(), t_in_c[linked].tolist(), dew_c[linked].tolist(), strict=True
    ):
        try:
            target[k] = rh_at(temp, dew, unit)
        except ValueError:
            pass
    return _Series(
        t_us=times,
        rh=rh,
        pairs=links & np.isfinite(target),
        target_c=target,
        e_cool_c=_centred(e_cool),
        e_dehum_c=_centred(e_dehum),
    )


def _step_rh(
    p: HumidityParams,
    rh: Any,
    target: Any,
    e_cool: Any,
    e_dehum: Any,
) -> Any:
    """The model equation, clamped to 0-100; elementwise on numpy arrays too.

    `target` is the outdoor-air humidity at the indoor temperature, or None to
    leave the outdoor term out.
    """
    change = p.k_cool * e_cool + p.k_dehum * e_dehum
    if target is not None:
        change = change + p.k_out * (target - rh)
    return np.clip(rh + change, 0.0, 100.0)


def predict_rh(
    p: HumidityParams | None,
    rh: float,
    t_in: float,
    dew_out: float | None,
    e_cool: float,
    e_dehum: float,
    unit: str,
) -> float:
    """Average indoor relative humidity (%) of the next step, clamped to 0-100.

    `rh` is this step's average indoor RH. `t_in`, `dew_out`, `e_cool` and
    `e_dehum` are the drivers between this step and the next (see the module
    docstring); a planner passes the step's own planned indoor temperature,
    forecast outdoor dew point and planned energies (kWh). Without params
    (`p` None) `rh` comes back unchanged; without an outdoor dew point
    (`dew_out` None) the outdoor term is left out.

    Raises ValueError for an unsupported unit or an input that is not a
    finite real number (`dew_out` may also be None). The indoor temperature
    and dew point are range-checked (by `psychro.rh_at`) only when the
    outdoor term is computed, that is when both `p` and `dew_out` are given;
    out of that range it raises ValueError too.
    """
    check_unit(unit)
    rh_now = check_finite(rh, "rh")
    temp = check_finite(t_in, "t_in")
    dew = None if dew_out is None else check_finite(dew_out, "dew_out")
    cool = check_finite(e_cool, "e_cool")
    dehum = check_finite(e_dehum, "e_dehum")
    if p is None:
        return rh_now
    target = None if dew is None else rh_at(temp, dew, unit)
    return float(_step_rh(p, rh_now, target, cool, dehum))


def fit_humidity(
    samples: Sequence[Sample], now: datetime, *, unit: str = UNIT_F
) -> HumidityParams | None:
    """Fit the humidity model to `samples`; None if there is no usable model.

    Regresses each pair's change in average indoor RH on the pair's
    interval-centred drivers (see the module docstring), without an
    intercept. `now` must be time-zone aware (the fit itself does not depend
    on it). `unit` is the unit of the samples' temperatures and dew points.
    `rmse` is the 4-hour-ahead rollout RMSE (%RH) over the last 7 days, None
    when no complete window exists, and `n_samples` the number of pairs the
    fit used.

    A mode (cooling or dehumidifier) is missing when fewer than 16 pairs have
    centred energy > 0 for it. Its coefficient is then 0.0, and the few pairs
    that did use it are left out of the fit (they would otherwise show as
    unexplained drops). A fitted `k_cool` or `k_dehum` above 0 (energy adding
    moisture: physically wrong) is set to 0.0 and the model refitted without
    that term, keeping its pairs; this repeats until no energy coefficient is
    positive.

    The rollout that gives `rmse` still runs over a missing mode's excluded
    pairs (with its coefficient 0.0), so `rmse` reflects the model as it will
    be used there too.

    Returns None, so the caller falls back to its rules: with fewer than 192
    pairs used (2 days of 15-minute steps); when the fit fails or gives
    non-finite coefficients; when the final fit is rank-deficient (its terms
    cannot be told apart, such as dehumidifier energy always proportional to
    cooling energy); or when `k_out` is not between 0 and 1, exclusive (at
    or below 0 indoor humidity does not drift toward the outdoor air's; at or
    above 1 a step would reach or overshoot it).
    """
    check_unit(unit)
    check_aware(now, "now")
    series = _series(samples, unit)
    valid = series.pairs
    energies = {"cool": series.e_cool_c, "dehum": series.e_dehum_c}
    terms = []
    used = valid.copy()
    for name, energy in energies.items():
        active = valid & (energy > 0)
        if int(np.count_nonzero(active)) >= MIN_MODE_PAIRS:
            terms.append(name)
        else:
            used &= ~active
    pairs = np.nonzero(used)[0]
    n_pairs = int(pairs.size)
    if n_pairs < MIN_PAIRS:
        return None

    rh = series.rh[pairs]
    y = series.rh[pairs + 1] - rh
    gap = series.target_c[pairs] - rh
    while True:
        x = np.column_stack([gap] + [energies[name][pairs] for name in terms])
        fit = _lstsq(x, y)
        if fit is None:
            return None
        coefs, rank = fit
        fitted = dict(zip(terms, coefs[1:], strict=True))
        wrong = [name for name, c in fitted.items() if c > 0]
        if not wrong:
            break
        terms = [name for name in terms if name not in wrong]
    k_out = coefs[0]
    if rank < x.shape[1] or not 0 < k_out < 1:
        return None

    params = HumidityParams(
        k_out=k_out,
        k_cool=fitted.get("cool", 0.0),
        k_dehum=fitted.get("dehum", 0.0),
        rmse=None,
        n_samples=n_pairs,
    )
    rmse = _rollout_rmse(params, series, DEFAULT_HORIZON_STEPS, DEFAULT_QUALITY_DAYS)
    return replace(params, rmse=rmse)


def _rollout_rmse(
    p: HumidityParams, series: _Series, horizon: int, days: int
) -> float | None:
    """`model.rollout_rmse` for RH: same windows, error at the horizon end only.

    A window needs `horizon` consecutive pairs (unknown targets break it like
    gaps). Returns None when there is no complete window.
    """
    starts = _window_starts(series.t_us, series.pairs, horizon, days)
    if starts.size == 0:
        return None
    x = series.rh[starts]
    with np.errstate(over="ignore", invalid="ignore"):
        for j in range(horizon):
            k = starts + j
            x = _step_rh(
                p, x, series.target_c[k], series.e_cool_c[k], series.e_dehum_c[k]
            )
        err = x - series.rh[starts + horizon]
    return _rmse(err)


# --- Dehumidify decisions ---------------------------------------------------


def dehumidifier_should_run(
    rh: float, goal: float, price_now: float, cheapest_price_next_6h: float
) -> bool:
    """Whether the standalone dehumidifier should run now.

    It runs when indoor RH is more than 5 points above the goal, whatever the
    price, or when RH is above the goal and the price now is no higher than
    the cheapest price over the next 6 hours. At exactly goal + 5 it waits for
    the cheap price. All inputs must be finite real numbers (ValueError
    otherwise).
    """
    rh_now = check_finite(rh, "rh")
    target = check_finite(goal, "goal")
    now = check_finite(price_now, "price_now")
    cheapest = check_finite(cheapest_price_next_6h, "cheapest_price_next_6h")
    if rh_now > target + DEHUM_URGENT_MARGIN:
        return True
    return rh_now > target and now <= cheapest


def hvac_dehumidify_adjust(
    rh: float, goal: float, cooling_regime: bool, plan_high: float, s: ComfortSettings
) -> tuple[float, bool]:
    """Lower the cooling setpoint to pull moisture out; returns (new_high, low_fan).

    Only while cooling (`cooling_regime`) with indoor RH above the goal: the
    planned high setpoint drops by up to `s.dehum_max_overcool`, but not below
    `s.dehum_cool_floor`, and never rises above `plan_high` (a plan already
    below the floor is kept). `low_fan` is True whenever RH is above the goal
    while cooling, even if the setpoint cannot go lower: a low fan speed
    removes more moisture. Otherwise, including mild muggy weather outside the
    cooling regime, the plan is unchanged and `low_fan` is False.

    `rh`, `goal` and `plan_high` must be finite real numbers and
    `cooling_regime` a bool or numpy bool (ValueError otherwise).
    """
    rh_now = check_finite(rh, "rh")
    target = check_finite(goal, "goal")
    high = check_finite(plan_high, "plan_high")
    cooling = check_bool(cooling_regime, "cooling_regime")
    if not cooling or rh_now <= target:
        return high, False
    lowered = max(high - s.dehum_max_overcool, s.dehum_cool_floor)
    return float(min(high, lowered)), True

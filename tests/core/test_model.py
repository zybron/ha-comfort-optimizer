"""Tests for the learned first-order thermal model."""

from __future__ import annotations

import dataclasses
import math
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from custom_components.comfort_optimizer.core.comfort import temp_delta
from custom_components.comfort_optimizer.core.model import (
    fit_thermal,
    margin_for,
    next_mass,
    predict_step,
    rollout_rmse,
    stored_heat,
)
from custom_components.comfort_optimizer.core.types import Sample, ThermalParams
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

T0 = datetime(2026, 7, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)
DAY = 96  # steps per day
NOW = datetime(2026, 8, 1, tzinfo=UTC)

TRUE_A = 0.02
TRUE_G = 0.05
TRUE_C_COOL = -0.8
TRUE_C_HEAT = 0.9
SEED = 7
# make_samples settings for a hot spell: the house never heats.
COOLING_ONLY = {"t_out_lo": 75.0, "t_out_hi": 95.0, "heat_below": -math.inf}


SUB = 15  # one-minute sub-steps per 15-minute step
QUANTUM = 0.18  # sensor resolution: 0.1 C is 0.18 F


def _t_out(minute: float, lo: float, hi: float) -> float:
    """Daily sine between lo and hi, coolest at 03:00 and warmest at 15:00."""
    mid = (lo + hi) / 2
    amp = (hi - lo) / 2
    return mid + amp * math.sin(2 * math.pi * (minute / (DAY * SUB) - 0.375))


def _sample(k: int, t_in: float, t_out: float, e_cool: float, e_heat: float, start=T0):
    return Sample(
        t=start + k * STEP,
        t_in=t_in,
        t_out=t_out,
        e_cool=e_cool,
        e_heat=e_heat,
        rh_in=None,
        dew_out=None,
        e_dehum=0.0,
        occupied=None,
    )


def make_samples(
    steps: int,
    *,
    seed: int = SEED,
    a: float = TRUE_A,
    g: float = TRUE_G,
    c_cool: float = TRUE_C_COOL,
    c_heat: float = TRUE_C_HEAT,
    noise: float = 0.05,
    sensor_noise: float = 0.02,
    t_out_lo: float = 55.0,
    t_out_hi: float = 90.0,
    cool_above: float = 75.0,
    heat_below: float = 71.0,
    t_in0: float = 73.0,
    start: datetime = T0,
    energy: float | None = None,
    heat_steps: range = range(0),
) -> list[Sample]:
    """Simulate a house under a thermostat-like rule, as the pipeline sees it.

    The per-step model is integrated over 1-minute sub-steps, with each step's
    energy spread evenly over its 15 minutes. Outdoor temperature follows
    `_t_out`. At the start of each step the thermostat cools when indoor is
    above `cool_above` and heats when below `heat_below` (always heats in
    `heat_steps`), using a random 0.2-0.8 kWh (or `energy` kWh, if given).
    Process noise totals sd `noise` per step. Every minute both sensors are
    read with Gaussian noise of sd `sensor_noise`, quantised to QUANTUM, and
    each emitted sample holds the step's averages of those readings, like
    `samples.resample`.
    """
    rng = np.random.default_rng(seed)
    minutes = steps * SUB
    process = rng.normal(0.0, noise / math.sqrt(SUB), minutes)
    noise_in = rng.normal(0.0, sensor_noise, minutes)
    noise_out = rng.normal(0.0, sensor_noise, minutes)
    kwh = rng.uniform(0.2, 0.8, steps) if energy is None else np.full(steps, energy)
    out = []
    t_in = t_in0
    for k in range(steps):
        e_heat = kwh[k] if k in heat_steps or t_in < heat_below else 0.0
        e_cool = kwh[k] if t_in > cool_above and not e_heat else 0.0
        sum_in = sum_out = 0.0
        for m in range(k * SUB, (k + 1) * SUB):
            t_out = _t_out(m, t_out_lo, t_out_hi)
            sum_in += round((t_in + noise_in[m]) / QUANTUM) * QUANTUM
            sum_out += round((t_out + noise_out[m]) / QUANTUM) * QUANTUM
            t_in += (a * (t_out - t_in) + g + c_cool * e_cool + c_heat * e_heat) / SUB
            t_in += process[m]
        out.append(
            _sample(k, sum_in / SUB, sum_out / SUB, float(e_cool), float(e_heat), start)
        )
    return out


def exact_samples(steps: int, p: ThermalParams | None = None, *, seed: int = SEED):
    """Samples that the centred model reproduces exactly.

    Energies follow a fixed schedule (cooling 12:00-20:00, heating 00:00-06:00,
    random 0.2-0.8 kWh) and each step's indoor average comes from
    `predict_step` with the interval-centred drivers.
    """
    p = p or params()
    rng = np.random.default_rng(seed)
    t_out = [_t_out(k * SUB, 55.0, 90.0) for k in range(steps)]
    hours = [(k % DAY) / 4 for k in range(steps)]
    e_cool = [rng.uniform(0.2, 0.8) if 12 <= h < 20 else 0.0 for h in hours]
    e_heat = [rng.uniform(0.2, 0.8) if h < 6 else 0.0 for h in hours]
    t_in = [73.0]
    for k in range(steps - 1):
        t_in.append(
            predict_step(
                p,
                t_in[k],
                (t_out[k] + t_out[k + 1]) / 2,
                (e_cool[k] + e_cool[k + 1]) / 2,
                (e_heat[k] + e_heat[k + 1]) / 2,
            )
        )
    return [_sample(k, t_in[k], t_out[k], e_cool[k], e_heat[k]) for k in range(steps)]


def params(**changes) -> ThermalParams:
    base = ThermalParams(
        a=TRUE_A,
        g=TRUE_G,
        c_cool=TRUE_C_COOL,
        c_heat=TRUE_C_HEAT,
        max_cool_kwh=0.8,
        max_heat_kwh=0.8,
        rmse=0.2,
        n_samples=1000,
        low_confidence=False,
        fitted_at=NOW,
    )
    return dataclasses.replace(base, **changes)


def within(value: float, true: float, rel: float = 0.10) -> bool:
    return abs(value - true) <= rel * abs(true)


# --- fit_thermal: recovery and confidence -----------------------------------


def test_recovers_known_params_within_10_percent():
    samples = make_samples(10 * DAY)
    p = fit_thermal(samples, NOW)
    assert p is not None
    assert within(p.a, TRUE_A)
    assert within(p.g, TRUE_G)
    assert within(p.c_cool, TRUE_C_COOL)
    assert within(p.c_heat, TRUE_C_HEAT)
    assert p.low_confidence is False
    assert p.n_samples == 10 * DAY - 1
    assert p.fitted_at == NOW
    assert p.rmse is not None and 0 < p.rmse < 0.5


def test_non_centred_regression_would_fail_recovery():
    # Regressing step averages on each step's own drivers attributes half of
    # every effect to the wrong step; the centred fit above avoids this.
    samples = make_samples(10 * DAY)
    t_in = np.array([s.t_in for s in samples])
    t_out = np.array([s.t_out for s in samples])
    e_cool = np.array([s.e_cool for s in samples])
    e_heat = np.array([s.e_heat for s in samples])
    x = np.column_stack(
        [t_out[:-1] - t_in[:-1], np.ones(len(samples) - 1), e_cool[:-1], e_heat[:-1]]
    )
    a, g, c_cool, c_heat = np.linalg.lstsq(x, np.diff(t_in), rcond=None)[0]
    assert not within(c_cool, TRUE_C_COOL, 0.25)
    assert not within(c_heat, TRUE_C_HEAT, 0.25)
    assert not within(a, TRUE_A, 0.20)


def test_synthetic_data_is_averaged_and_quantised():
    samples = make_samples(DAY)
    # Averages of 15 readings on a 0.18 grid: multiples of 0.18 / 15 = 0.012.
    for s in samples:
        assert abs(s.t_in / 0.012 - round(s.t_in / 0.012)) < 1e-6


def test_synthetic_data_uses_both_modes():
    samples = make_samples(10 * DAY)
    assert sum(s.e_cool > 0 for s in samples) > 50
    assert sum(s.e_heat > 0 for s in samples) > 50
    assert not any(s.e_cool > 0 and s.e_heat > 0 for s in samples)


def test_rmse_is_the_rollout_error():
    samples = make_samples(10 * DAY)
    p = fit_thermal(samples, NOW)
    assert p.rmse == rollout_rmse(p, samples)


def test_max_kwh_is_95th_percentile_of_nonzero_energy():
    samples = make_samples(10 * DAY)
    p = fit_thermal(samples, NOW)
    cool = [s.e_cool for s in samples if s.e_cool > 0]
    heat = [s.e_heat for s in samples if s.e_heat > 0]
    assert p.max_cool_kwh == float(np.percentile(cool, 95))
    assert p.max_heat_kwh == float(np.percentile(heat, 95))
    assert type(p.max_cool_kwh) is float and type(p.a) is float


def test_one_day_returns_none():  # Review Focus 5
    assert fit_thermal(make_samples(DAY), NOW) is None


def test_no_samples_returns_none():
    assert fit_thermal([], NOW) is None


def test_two_day_threshold_is_192_pairs():
    assert fit_thermal(make_samples(192), NOW) is None  # 191 pairs
    p = fit_thermal(make_samples(193), NOW)  # 192 pairs
    assert p is not None
    assert p.n_samples == 192
    assert p.low_confidence is True


def test_three_days_is_low_confidence():
    p = fit_thermal(make_samples(3 * DAY), NOW)
    assert p is not None
    assert p.n_samples == 3 * DAY - 1
    assert p.low_confidence is True


def test_seven_day_threshold_is_672_pairs():
    assert fit_thermal(make_samples(672), NOW).low_confidence is True  # 671 pairs
    p = fit_thermal(make_samples(673), NOW)  # 672 pairs
    assert p.n_samples == 672
    assert p.low_confidence is False


def test_cooling_only_borrows_heat_coefficient():
    samples = make_samples(10 * DAY, **COOLING_ONLY)
    assert not any(s.e_heat > 0 for s in samples)
    p = fit_thermal(samples, NOW)
    assert p.low_confidence is True
    assert within(p.c_cool, TRUE_C_COOL)
    assert p.c_heat > 0
    assert p.c_heat == abs(p.c_cool)
    assert p.max_heat_kwh == p.max_cool_kwh > 0


def test_heating_only_borrows_cool_coefficient():
    samples = make_samples(10 * DAY, t_out_lo=35, t_out_hi=60, cool_above=math.inf)
    assert not any(s.e_cool > 0 for s in samples)
    p = fit_thermal(samples, NOW)
    assert p.low_confidence is True
    assert within(p.c_heat, TRUE_C_HEAT)
    assert p.c_cool < 0
    assert p.c_cool == -abs(p.c_heat)
    assert p.max_cool_kwh == p.max_heat_kwh > 0


def test_no_hvac_uses_placeholders():
    samples = make_samples(10 * DAY, cool_above=math.inf, heat_below=-math.inf)
    p = fit_thermal(samples, NOW)
    assert p.low_confidence is True
    assert within(p.a, TRUE_A)
    assert within(p.g, TRUE_G, 0.25)
    assert (p.c_cool, p.c_heat) == (-1.0, 1.0)
    assert (p.max_cool_kwh, p.max_heat_kwh) == (0.0, 0.0)


def test_rare_mode_is_treated_as_missing():
    # 2 heated steps give 3 pairs with centred heating energy > 0.
    samples = make_samples(10 * DAY, heat_steps=range(400, 402), **COOLING_ONLY)
    assert sum(s.e_heat > 0 for s in samples) == 2
    p = fit_thermal(samples, NOW)
    assert p.low_confidence is True
    assert p.c_heat == abs(p.c_cool)
    assert p.max_heat_kwh == p.max_cool_kwh
    assert p.n_samples == 10 * DAY - 1 - 3  # the heated pairs are left out
    assert within(p.c_cool, TRUE_C_COOL)


def test_mode_needs_16_pairs():
    # A run of r heated steps gives r + 1 pairs with centred heating > 0.
    fifteen = fit_thermal(
        make_samples(10 * DAY, heat_steps=range(400, 414), **COOLING_ONLY), NOW
    )
    assert fifteen.n_samples == 10 * DAY - 1 - 15
    assert fifteen.c_heat == abs(fifteen.c_cool)
    assert fifteen.low_confidence is True
    sixteen = fit_thermal(
        make_samples(10 * DAY, heat_steps=range(400, 415), **COOLING_ONLY), NOW
    )
    assert sixteen.n_samples == 10 * DAY - 1
    assert sixteen.c_heat != abs(sixteen.c_cool)
    assert within(sixteen.c_heat, TRUE_C_HEAT, 0.25)
    assert sixteen.low_confidence is False


def test_wrong_sign_is_low_confidence_and_not_clamped():
    samples = make_samples(10 * DAY, c_cool=0.3)
    p = fit_thermal(samples, NOW)
    assert p.low_confidence is True
    assert within(p.c_cool, 0.3)
    assert within(p.c_heat, TRUE_C_HEAT)


def test_rank_deficient_fit_is_low_confidence():
    # Always cooling or heating at a constant 0.5 kWh: e_cool + e_heat is the
    # same every step, so the energy terms cannot be told apart from g.
    samples = make_samples(10 * DAY, cool_above=73.0, heat_below=73.0, t_in0=73.1, energy=0.5)
    assert all(s.e_cool + s.e_heat == 0.5 for s in samples)
    p = fit_thermal(samples, NOW)
    assert p is not None
    # Nothing else would make this fit low-confidence.
    assert p.n_samples >= 672
    assert p.c_cool < 0 < p.c_heat
    assert p.rmse < 1.5
    assert p.low_confidence is True


def test_high_rollout_error_is_low_confidence():
    p = fit_thermal(make_samples(10 * DAY, noise=0.6), NOW)
    assert p.rmse > 1.5
    assert p.low_confidence is True


def test_rmse_threshold_scales_with_unit():
    samples = make_samples(10 * DAY, noise=0.35)
    in_f = fit_thermal(samples, NOW, unit=UNIT_F)
    in_c = fit_thermal(samples, NOW, unit=UNIT_C)
    assert temp_delta(UNIT_C, 1.5) < in_f.rmse <= 1.5
    assert in_f.low_confidence is False
    assert in_c.low_confidence is True
    assert in_c.rmse == in_f.rmse


def test_no_complete_rollout_window_is_low_confidence():
    # 14 blocks of 16 consecutive samples (15 pairs each), 1 h apart: enough
    # pairs to fit, but no 17-sample window for the 4-hour rollout.
    full = make_samples(14 * 20)
    samples = [s for k, s in enumerate(full) if k % 20 < 16]
    p = fit_thermal(samples, NOW)
    assert p is not None
    assert p.n_samples == 14 * 15
    assert p.rmse is None
    assert p.low_confidence is True


# --- fit_thermal: pairing ---------------------------------------------------


def test_gap_breaks_pairs():
    samples = make_samples(10 * DAY)
    del samples[500]
    p = fit_thermal(samples, NOW)
    assert p.n_samples == 10 * DAY - 3


def test_pairs_must_be_exactly_one_step_apart():
    samples = make_samples(10 * DAY)
    shifted = samples[:500] + [
        dataclasses.replace(s, t=s.t + timedelta(microseconds=1)) for s in samples[500:]
    ]
    assert fit_thermal(shifted, NOW).n_samples == 10 * DAY - 2


def test_no_pair_spans_a_gap():
    first = make_samples(5 * DAY, seed=2)
    second = make_samples(
        5 * DAY, seed=3, t_in0=60.0, start=first[-1].t + STEP + timedelta(hours=1)
    )
    p = fit_thermal(first + second, NOW)
    assert p.n_samples == 2 * (5 * DAY - 1)
    assert within(p.a, TRUE_A)
    assert within(p.g, TRUE_G)
    assert within(p.c_cool, TRUE_C_COOL)
    assert within(p.c_heat, TRUE_C_HEAT)


def test_unsorted_samples_give_the_same_fit():
    samples = make_samples(10 * DAY)
    shuffled = list(samples)
    np.random.default_rng(7).shuffle(shuffled)
    assert fit_thermal(shuffled, NOW) == fit_thermal(samples, NOW)


def test_non_finite_samples_are_skipped():
    samples = make_samples(10 * DAY)
    samples[100] = dataclasses.replace(samples[100], t_in=math.nan)
    samples[300] = dataclasses.replace(samples[300], e_cool=math.inf)
    samples[500] = dataclasses.replace(samples[500], t_out=None)
    p = fit_thermal(samples, NOW)
    assert p.n_samples == 10 * DAY - 1 - 6
    assert within(p.a, TRUE_A)
    assert math.isfinite(p.rmse)


def test_samples_without_aware_time_are_skipped():
    samples = make_samples(10 * DAY)
    samples[200] = dataclasses.replace(samples[200], t=samples[200].t.replace(tzinfo=None))
    assert fit_thermal(samples, NOW).n_samples == 10 * DAY - 3


def test_fit_rejects_naive_now_and_bad_unit():
    samples = make_samples(3 * DAY)
    with pytest.raises(ValueError, match="now"):
        fit_thermal(samples, datetime(2026, 8, 1))
    with pytest.raises(ValueError, match="unit"):
        fit_thermal(samples, NOW, unit="K")


# --- predict_step and rollout_rmse ------------------------------------------


def test_predict_step():
    p = params()
    expected = 72.0 + 0.02 * (90.0 - 72.0) + 0.05 - 0.8 * 0.5 + 0.9 * 0.0
    assert predict_step(p, 72.0, 90.0, 0.5, 0.0) == pytest.approx(expected)


def test_rollout_error_is_at_horizon_end():
    p = params()
    samples = make_samples(3)
    actual_end = 80.0
    samples[2] = dataclasses.replace(samples[2], t_in=actual_end)
    x = samples[0].t_in
    for s, nxt in zip(samples[:2], samples[1:], strict=True):
        # Interval-centred drivers between the two step averages.
        x = predict_step(
            p,
            x,
            (s.t_out + nxt.t_out) / 2,
            (s.e_cool + nxt.e_cool) / 2,
            (s.e_heat + nxt.e_heat) / 2,
        )
    assert rollout_rmse(p, samples, horizon_steps=2) == pytest.approx(abs(x - actual_end))


def test_rollout_zero_noise_is_about_zero():
    samples = exact_samples(10 * DAY)
    assert rollout_rmse(params(), samples) < 1e-9


def test_rollout_without_complete_window_is_none():
    samples = exact_samples(16)  # a 16-step window needs 17 samples
    assert rollout_rmse(params(), samples) is None
    assert rollout_rmse(params(), []) is None
    gappy = [s for k, s in enumerate(make_samples(10 * DAY)) if k % 10]
    assert rollout_rmse(params(), gappy) is None


def test_rollout_only_uses_recent_days():
    samples = exact_samples(3 * DAY)
    # Corrupt the first day only.
    samples[:DAY] = [dataclasses.replace(s, t_in=s.t_in + 5.0) for s in samples[:DAY]]
    assert rollout_rmse(params(), samples, days=1) < 1e-9
    assert rollout_rmse(params(), samples, days=3) > 0.5


def test_rollout_skips_non_finite_samples():
    samples = exact_samples(3 * DAY)
    samples[150] = dataclasses.replace(samples[150], t_in=math.nan)
    assert rollout_rmse(params(), samples) < 1e-9


def test_rollout_diverging_model_is_inf():
    samples = exact_samples(3 * DAY)
    assert rollout_rmse(params(a=1e300), samples) == math.inf


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, None, "16"])
def test_rollout_rejects_bad_horizon_and_days(bad):
    samples = make_samples(3 * DAY)
    with pytest.raises(ValueError, match="horizon_steps"):
        rollout_rmse(params(), samples, horizon_steps=bad)
    with pytest.raises(ValueError, match="days"):
        rollout_rmse(params(), samples, days=bad)


def test_rollout_error_message_has_no_numpy_repr():
    with pytest.raises(ValueError) as err:
        rollout_rmse(params(), [], horizon_steps=np.int64(0))
    assert str(err.value) == "horizon_steps must be a positive integer, got 0"


def test_rollout_accepts_numpy_integers():
    samples = exact_samples(3 * DAY)
    assert rollout_rmse(params(), samples, horizon_steps=np.int64(4), days=np.int32(2)) < 1e-9


def test_120_day_fit_and_rollout_is_fast():
    samples = make_samples(120 * DAY)
    started = time.perf_counter()
    p = fit_thermal(samples, NOW)
    rollout_rmse(p, samples)
    assert time.perf_counter() - started < 3.0
    assert p.n_samples == 120 * DAY - 1


# --- margin_for ---------------------------------------------------------------


def test_margin_without_model_is_max():
    assert margin_for(None, UNIT_F) == 1.5
    assert margin_for(None, UNIT_C) == temp_delta(UNIT_C, 1.5)


def test_margin_low_confidence_or_unknown_rmse_is_max():
    assert margin_for(params(low_confidence=True, rmse=0.2), UNIT_F) == 1.5
    assert margin_for(params(rmse=None), UNIT_F) == 1.5
    assert margin_for(params(rmse=None), UNIT_C) == temp_delta(UNIT_C, 1.5)
    assert margin_for(params(rmse=math.nan), UNIT_F) == 1.5


def test_margin_clamps_to_min():
    assert margin_for(params(rmse=0.2), UNIT_F) == 0.5


def test_margin_scales_with_rmse():
    assert margin_for(params(rmse=0.6), UNIT_F) == pytest.approx(0.9)


def test_margin_clamps_to_max():
    assert margin_for(params(rmse=3.0), UNIT_F) == 1.5
    assert margin_for(params(rmse=math.inf), UNIT_F) == 1.5


def test_margin_celsius():
    # 1.5 * 0.2 is 0.30000000000000004 in floats, just above the 0.3 floor.
    assert margin_for(params(rmse=0.2), UNIT_C) == pytest.approx(temp_delta(UNIT_C, 0.5))
    assert margin_for(params(rmse=0.1), UNIT_C) == temp_delta(UNIT_C, 0.5)
    assert margin_for(params(rmse=0.4), UNIT_C) == pytest.approx(0.6)
    assert margin_for(params(rmse=3.0), UNIT_C) == temp_delta(UNIT_C, 1.5)


def test_margin_rejects_bad_unit():
    with pytest.raises(ValueError):
        margin_for(None, "K")


def test_thermal_params_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        params().a = 1.0  # type: ignore[misc]


# --- stored heat --------------------------------------------------------------


def _flat(*temps: tuple[int, float]) -> list[Sample]:
    """Samples at (step index, indoor temperature); the rest is constant."""
    return [_sample(k, t_in, 70.0, 0.0, 0.0) for k, t_in in temps]


def test_stored_heat_of_a_constant_temperature_is_that_temperature():
    samples = _flat(*((k, 70.0) for k in range(10)))
    assert stored_heat(samples) == pytest.approx(70.0)


def test_stored_heat_follows_one_step_slowly():
    assert stored_heat(_flat((0, 70.0), (1, 80.0))) == pytest.approx(70 + 10 / 48)


def test_stored_heat_catches_up_across_a_long_gap():
    assert stored_heat(_flat((0, 70.0), (5 * DAY, 80.0))) > 79.9


def test_stored_heat_without_samples_and_with_one():
    assert stored_heat([]) is None
    assert stored_heat(_flat((0, 71.5))) == pytest.approx(71.5)


def test_next_mass_moves_a_48th_of_the_way():
    assert next_mass(70.0, 80.0) == pytest.approx(70 + 10 / 48)


def test_predict_step_adds_the_stored_heat_term_only_when_given_a_mass():
    p = ThermalParams(
        a=0.02, g=0.0, c_cool=-1.0, c_heat=1.0, max_cool_kwh=1.0,
        max_heat_kwh=1.0, rmse=None, n_samples=0, low_confidence=True,
        fitted_at=NOW, b=0.1,
    )
    without = predict_step(p, 70.0, 70.0, 0.0, 0.0)
    assert without == pytest.approx(70.0)
    assert predict_step(p, 70.0, 70.0, 0.0, 0.0, mass=80.0) == pytest.approx(71.0)


# --- fitting the stored-heat term ---------------------------------------------


def heat_samples(b: float, *, days: int = 20, unit: str = UNIT_F) -> list[Sample]:
    """Exact samples of a house with stored heat, with a cold spell at the end."""
    steps = days * DAY
    rng = np.random.default_rng(SEED)
    cold = [20.0 if k >= (days - 5) * DAY else 0.0 for k in range(steps)]
    t_out = [_t_out(k * SUB, 55.0, 90.0) - cold[k] for k in range(steps)]
    hours = [(k % DAY) / 4 for k in range(steps)]
    e_cool = [rng.uniform(0.2, 0.8) if 12 <= h < 20 else 0.0 for h in hours]
    e_heat = [rng.uniform(0.2, 0.8) if h < 6 else 0.0 for h in hours]
    p = params(b=b)
    t_in = [73.0]
    mass = 73.0
    for k in range(steps - 1):
        t_next = predict_step(
            p,
            t_in[k],
            (t_out[k] + t_out[k + 1]) / 2,
            (e_cool[k] + e_cool[k + 1]) / 2,
            (e_heat[k] + e_heat[k + 1]) / 2,
            mass=mass,
        )
        t_in.append(t_next)
        mass = next_mass(mass, t_next)
    if unit == UNIT_C:
        t_in = [(t - 32) * 5 / 9 for t in t_in]
        t_out = [(t - 32) * 5 / 9 for t in t_out]
    return [_sample(k, t_in[k], t_out[k], e_cool[k], e_heat[k]) for k in range(steps)]


def test_fit_recovers_the_stored_heat_of_a_house_that_has_it():
    p = fit_thermal(heat_samples(0.15), NOW)
    assert p.b == pytest.approx(0.15, abs=0.02)
    assert p.rmse < 0.5 * p.rmse_simple


def test_fit_without_stored_heat_is_no_worse_than_before():
    p = fit_thermal(heat_samples(0.0), NOW)
    assert p.b == 0.0 or p.rmse <= p.rmse_simple + 0.05


def test_fit_never_uses_a_negative_stored_heat_term():
    p = fit_thermal(heat_samples(-0.005), NOW)
    assert p.b == 0.0
    assert p.rmse == p.rmse_simple


def test_stored_heat_fit_is_the_same_in_celsius():
    f = fit_thermal(heat_samples(0.15), NOW)
    c = fit_thermal(heat_samples(0.15, unit=UNIT_C), NOW, unit=UNIT_C)
    assert c.b > 0.1
    assert c.b == pytest.approx(f.b, abs=0.02)
    assert c.rmse == pytest.approx(f.rmse * 5 / 9, abs=0.02)


def test_rollout_does_not_use_indoor_readings_inside_the_window():
    samples = heat_samples(0.15, days=3)[:17]
    changed = [samples[0]] + [
        dataclasses.replace(s, t_in=s.t_in + 3) for s in samples[1:-1]
    ] + [samples[-1]]
    p = params(b=0.15)
    assert rollout_rmse(p, changed) == pytest.approx(rollout_rmse(p, samples))


def test_fit_can_leave_the_stored_heat_out():
    p = fit_thermal(heat_samples(0.15), NOW, use_stored_heat=False)
    assert p.b == 0.0
    assert p.rmse == p.rmse_simple

"""Tests for the learned humidity model and the dehumidify decision rules."""

from __future__ import annotations

import dataclasses
import math
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from custom_components.comfort_optimizer.core import humidity
from custom_components.comfort_optimizer.core.comfort import defaults_for_unit
from custom_components.comfort_optimizer.core.humidity import (
    dehumidifier_should_run,
    fit_humidity,
    hvac_dehumidify_adjust,
    predict_rh,
)
from custom_components.comfort_optimizer.core.psychro import rh_at
from custom_components.comfort_optimizer.core.types import HumidityParams, Sample
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

T0 = datetime(2026, 7, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)
DAY = 96  # steps per day
NOW = datetime(2026, 8, 1, tzinfo=UTC)
SUB = 15  # one-minute sub-steps per 15-minute step
SEED = 7

TRUE_K_OUT = 0.05
TRUE_K_COOL = -2.0
TRUE_K_DEHUM = -3.0
RH_QUANTUM = 1.0  # humidity sensor resolution, %RH
T_QUANTUM = 0.18  # temperature sensor resolution: 0.1 C is 0.18 F


def _sine(minute: float, lo: float, hi: float, phase: float = 0.375) -> float:
    """Daily sine between lo and hi; with phase 0.375, coolest at 03:00."""
    mid = (lo + hi) / 2
    amp = (hi - lo) / 2
    return mid + amp * math.sin(2 * math.pi * (minute / (DAY * SUB) - phase))


def _sample(k, t_in, rh, dew, e_cool, e_dehum, start=T0):
    return Sample(
        t=start + k * STEP,
        t_in=t_in,
        t_out=80.0,
        e_cool=e_cool,
        e_heat=0.0,
        rh_in=rh,
        dew_out=dew,
        e_dehum=e_dehum,
        occupied=None,
    )


def make_samples(
    steps: int,
    *,
    seed: int = SEED,
    k_out: float = TRUE_K_OUT,
    k_cool: float = TRUE_K_COOL,
    k_dehum: float = TRUE_K_DEHUM,
    noise: float = 0.05,
    rh_sensor_noise: float = 0.3,
) -> list[Sample]:
    """Simulate a cooled, dehumidified house, as the pipeline sees it.

    Integrated over 1-minute sub-steps, each step's energy spread evenly over
    its 15 minutes. Outdoor temperature (72-94 F) and dew point (62-70 F) follow
    daily sines; indoor temperature follows a simple thermal model. At the
    start of each step the AC cools (random 0.2-0.8 kWh) when indoor is above
    75 F and the dehumidifier runs (random 0.1-0.4 kWh) when RH is above 58%,
    so the two modes overlap only partly. RH drifts per the humidity model
    with process noise totalling sd `noise` per step. Every minute the sensors
    are read with Gaussian noise (RH sd `rh_sensor_noise`) and quantised (RH
    to RH_QUANTUM, temperatures to T_QUANTUM), and each sample holds the
    step's averages of those readings, like `samples.resample`.
    """
    rng = np.random.default_rng(seed)
    minutes = steps * SUB
    process = rng.normal(0.0, noise / math.sqrt(SUB), minutes)
    noise_rh = rng.normal(0.0, rh_sensor_noise, minutes)
    noise_t = rng.normal(0.0, 0.02, minutes)
    noise_dew = rng.normal(0.0, 0.1, minutes)
    cool_kwh = rng.uniform(0.2, 0.8, steps)
    dehum_kwh = rng.uniform(0.1, 0.4, steps)
    out = []
    rh, t_in = 55.0, 74.0
    for k in range(steps):
        e_cool = float(cool_kwh[k]) if t_in > 75.0 else 0.0
        e_dehum = float(dehum_kwh[k]) if rh > 58.0 else 0.0
        sum_t = sum_rh = sum_dew = 0.0
        for m in range(k * SUB, (k + 1) * SUB):
            t_out = _sine(m, 72.0, 94.0)
            dew = _sine(m, 62.0, 70.0, 0.3)
            sum_t += round((t_in + noise_t[m]) / T_QUANTUM) * T_QUANTUM
            sum_rh += round((rh + noise_rh[m]) / RH_QUANTUM) * RH_QUANTUM
            sum_dew += round((dew + noise_dew[m]) / T_QUANTUM) * T_QUANTUM
            target = rh_at(t_in, dew, UNIT_F)
            rh += (k_out * (target - rh) + k_cool * e_cool + k_dehum * e_dehum) / SUB
            rh += process[m]
            t_in += (0.02 * (t_out - t_in) + 0.05 - 0.8 * e_cool) / SUB
        out.append(_sample(k, sum_t / SUB, sum_rh / SUB, sum_dew / SUB, e_cool, e_dehum))
    return out


def params(**changes) -> HumidityParams:
    base = HumidityParams(
        k_out=TRUE_K_OUT, k_cool=TRUE_K_COOL, k_dehum=TRUE_K_DEHUM, rmse=0.2, n_samples=1000
    )
    return dataclasses.replace(base, **changes)


def exact_samples(
    steps: int,
    p: HumidityParams | None = None,
    *,
    seed: int = SEED,
    cool: bool = True,
    dehum_steps: range | None = None,
    dehum_ratio: float | None = None,
    rh0: float = 55.0,
    unit: str = UNIT_F,
) -> list[Sample]:
    """Samples that the centred model reproduces exactly.

    Indoor temperature and outdoor dew point follow daily sines; cooling runs
    12:00-20:00 (unless `cool` is False) and the dehumidifier 00:00-06:00 (or
    only in `dehum_steps`, or always at `dehum_ratio` times the cooling
    energy), at random energies. Each step's RH comes from
    `predict_rh` with the interval-centred drivers.
    """
    p = p or params()
    rng = np.random.default_rng(seed)
    hours = [(k % DAY) / 4 for k in range(steps)]
    t_in = [_sine(k * SUB, 72.0, 77.0) for k in range(steps)]
    dew = [_sine(k * SUB, 60.0, 68.0, 0.3) for k in range(steps)]
    if unit == UNIT_C:
        t_in = [(x - 32) * 5 / 9 for x in t_in]
        dew = [(x - 32) * 5 / 9 for x in dew]
    e_cool = [float(rng.uniform(0.2, 0.8)) if cool and 12 <= h < 20 else 0.0 for h in hours]
    if dehum_ratio is not None:
        e_dehum = [dehum_ratio * e for e in e_cool]
    elif dehum_steps is None:
        e_dehum = [float(rng.uniform(0.1, 0.4)) if h < 6 else 0.0 for h in hours]
    else:
        e_dehum = [0.4 if k in dehum_steps else 0.0 for k in range(steps)]
    rh = [rh0]
    for k in range(steps - 1):
        rh.append(
            predict_rh(
                p,
                rh[k],
                (t_in[k] + t_in[k + 1]) / 2,
                (dew[k] + dew[k + 1]) / 2,
                (e_cool[k] + e_cool[k + 1]) / 2,
                (e_dehum[k] + e_dehum[k + 1]) / 2,
                unit,
            )
        )
    assert all(0 < x < 100 for x in rh)  # the clamp never binds
    return [_sample(k, t_in[k], rh[k], dew[k], e_cool[k], e_dehum[k]) for k in range(steps)]


def within(value: float, true: float, rel: float = 0.10) -> bool:
    return abs(value - true) <= rel * abs(true)


def exactly(value: float, true: float) -> bool:
    return value == pytest.approx(true, rel=1e-9, abs=1e-12)


# --- fit_humidity: recovery --------------------------------------------------


def test_recovers_known_params_within_10_percent():
    samples = make_samples(14 * DAY)
    p = fit_humidity(samples, NOW)
    assert p is not None
    assert within(p.k_out, TRUE_K_OUT)
    assert within(p.k_cool, TRUE_K_COOL)
    assert within(p.k_dehum, TRUE_K_DEHUM)
    assert p.n_samples == 14 * DAY - 1
    assert p.rmse is not None and 0 < p.rmse < 0.5
    assert type(p.k_out) is float and type(p.rmse) is float


def test_synthetic_data_is_averaged_quantised_and_uses_both_modes():
    samples = make_samples(14 * DAY)
    # Averages of 15 readings on a 1% grid: multiples of 1/15.
    for s in samples:
        assert abs(s.rh_in * SUB - round(s.rh_in * SUB)) < 1e-6
    assert sum(s.e_cool > 0 for s in samples) > 100
    assert sum(s.e_dehum > 0 for s in samples) > 100
    assert sum(s.e_cool > 0 and s.e_dehum > 0 for s in samples) > 10
    assert sum(s.e_cool > 0 and s.e_dehum == 0 for s in samples) > 10


def test_exact_data_recovers_params_and_rolls_out_without_error():
    samples = exact_samples(10 * DAY)
    p = fit_humidity(samples, NOW)
    assert exactly(p.k_out, TRUE_K_OUT)
    assert exactly(p.k_cool, TRUE_K_COOL)
    assert exactly(p.k_dehum, TRUE_K_DEHUM)
    assert p.n_samples == 10 * DAY - 1
    assert p.rmse < 1e-9


def test_exact_data_in_celsius():
    samples = exact_samples(10 * DAY, unit=UNIT_C)
    p = fit_humidity(samples, NOW, unit=UNIT_C)
    assert exactly(p.k_out, TRUE_K_OUT)
    assert exactly(p.k_cool, TRUE_K_COOL)
    assert exactly(p.k_dehum, TRUE_K_DEHUM)
    assert p.rmse < 1e-9


def test_rmse_is_the_4_hour_rollout_error_over_the_last_7_days():
    samples = make_samples(10 * DAY)
    p = fit_humidity(samples, NOW)
    cutoff = samples[-1].t - timedelta(days=7)
    errors = []
    for i in range(len(samples) - 16):
        if samples[i].t < cutoff:
            continue
        x = samples[i].rh_in
        for a, b in zip(samples[i : i + 16], samples[i + 1 : i + 17], strict=True):
            x = predict_rh(
                p,
                x,
                (a.t_in + b.t_in) / 2,
                (a.dew_out + b.dew_out) / 2,
                (a.e_cool + b.e_cool) / 2,
                (a.e_dehum + b.e_dehum) / 2,
                UNIT_F,
            )
        errors.append(x - samples[i + 16].rh_in)
    assert len(errors) == 7 * DAY - 15  # starts within 7 days, ending by the last sample
    assert p.rmse == pytest.approx(math.sqrt(sum(e * e for e in errors) / len(errors)))


def test_no_complete_rollout_window_gives_none_rmse():
    # 14 blocks of 16 consecutive samples (15 pairs each), 1 h apart: enough
    # pairs to fit, but no 17-sample window for the 4-hour rollout.
    full = exact_samples(14 * 20)
    samples = [s for k, s in enumerate(full) if k % 20 < 16]
    p = fit_humidity(samples, NOW)
    assert p is not None
    assert p.n_samples == 14 * 15
    assert p.rmse is None


# --- fit_humidity: thresholds, modes and signs --------------------------------


def test_needs_192_pairs():
    assert fit_humidity(exact_samples(192), NOW) is None  # 191 pairs
    p = fit_humidity(exact_samples(193), NOW)  # 192 pairs
    assert p is not None
    assert p.n_samples == 192


def test_no_samples_returns_none():
    assert fit_humidity([], NOW) is None


def test_dehum_mode_needs_16_pairs():
    # A run of r dehumidifier steps gives r + 1 pairs with centred energy > 0.
    fifteen = fit_humidity(exact_samples(10 * DAY, dehum_steps=range(400, 414)), NOW)
    assert fifteen.k_dehum == 0.0
    assert fifteen.n_samples == 10 * DAY - 1 - 15  # those pairs are left out
    assert exactly(fifteen.k_out, TRUE_K_OUT)
    assert exactly(fifteen.k_cool, TRUE_K_COOL)
    sixteen = fit_humidity(exact_samples(10 * DAY, dehum_steps=range(400, 415)), NOW)
    assert sixteen.n_samples == 10 * DAY - 1
    assert exactly(sixteen.k_dehum, TRUE_K_DEHUM)


def test_missing_cool_mode_is_zero():
    p = fit_humidity(exact_samples(10 * DAY, cool=False), NOW)
    assert p.k_cool == 0.0
    assert p.n_samples == 10 * DAY - 1
    assert exactly(p.k_out, TRUE_K_OUT)
    assert exactly(p.k_dehum, TRUE_K_DEHUM)


def test_no_energy_at_all_fits_k_out_only():
    p = fit_humidity(exact_samples(10 * DAY, cool=False, dehum_steps=range(0)), NOW)
    assert (p.k_cool, p.k_dehum) == (0.0, 0.0)
    assert exactly(p.k_out, TRUE_K_OUT)


def test_wrong_sign_k_cool_is_zeroed_and_refitted():
    samples = exact_samples(10 * DAY, params(k_cool=1.0))
    p = fit_humidity(samples, NOW)
    assert p.k_cool == 0.0
    assert p.k_out > 0
    assert p.k_dehum < 0
    assert p.n_samples == 10 * DAY - 1  # the cooling pairs stay in the fit
    assert p.rmse > 0.1  # the cooling effect is now unexplained


def test_wrong_sign_k_dehum_is_zeroed():
    p = fit_humidity(exact_samples(10 * DAY, params(k_dehum=1.5)), NOW)
    assert p.k_dehum == 0.0
    assert p.k_out > 0
    assert p.k_cool < 0


def test_both_wrong_signs_are_zeroed():
    p = fit_humidity(exact_samples(10 * DAY, params(k_cool=1.0, k_dehum=1.5)), NOW)
    assert (p.k_cool, p.k_dehum) == (0.0, 0.0)
    assert p.k_out > 0


def test_non_positive_k_out_returns_none():
    # Humidity drifting away from the outdoor air's: no usable model.
    samples = exact_samples(300, params(k_out=-0.002), cool=False, dehum_steps=range(0))
    assert fit_humidity(samples, NOW) is None


def test_zero_k_out_returns_none():
    # No drift toward the outdoor air's humidity at all (and no energy, so RH
    # never changes and the fitted k_out is exactly 0).
    samples = exact_samples(300, params(k_out=0.0), cool=False, dehum_steps=range(0))
    assert len({s.rh_in for s in samples}) == 1
    assert fit_humidity(samples, NOW) is None


@pytest.mark.parametrize("k_out", [1.0, 1.5])
def test_k_out_of_1_or_more_returns_none(k_out):
    # A step that reaches or overshoots the outdoor air's humidity is not physical.
    samples = exact_samples(10 * DAY, params(k_out=k_out))
    assert fit_humidity(samples, NOW) is None
    # Just below the bound the same kind of data fits exactly.
    p = fit_humidity(exact_samples(10 * DAY, params(k_out=0.99)), NOW)
    assert exactly(p.k_out, 0.99)


@pytest.mark.parametrize(
    ("k_out", "fits"), [(0.0, False), (1e-12, True), (0.999, True), (1.0, False)]
)
def test_k_out_bounds_are_exclusive(monkeypatch, k_out, fits):
    # Fitted data cannot be made to give exactly 0.0 or 1.0 with energy terms
    # in play (the k_out=1.0 data above fits 1.0000000000000009), so pin the
    # bounds by fixing the solver's answer.
    monkeypatch.setattr(humidity, "_lstsq", lambda x, y: ([k_out, -2.0, -3.0], 3))
    p = fit_humidity(exact_samples(10 * DAY), NOW)
    assert (p is not None) is fits
    if fits:
        assert (p.k_out, p.k_cool, p.k_dehum) == (k_out, -2.0, -3.0)


def test_rank_deficient_fit_returns_none():
    # Dehumidifier energy always half the cooling energy: k_cool and k_dehum
    # cannot be told apart, although the data fit perfectly.
    samples = exact_samples(10 * DAY, dehum_ratio=0.5)
    assert all(s.e_dehum == 0.5 * s.e_cool for s in samples)
    assert sum(s.e_dehum > 0 for s in samples) > 100
    assert fit_humidity(samples, NOW) is None


# --- fit_humidity: pairing ------------------------------------------------------


def test_missing_dew_point_breaks_pairs():
    samples = exact_samples(10 * DAY)
    samples[500] = dataclasses.replace(samples[500], dew_out=None)
    p = fit_humidity(samples, NOW)
    assert p.n_samples == 10 * DAY - 3
    assert exactly(p.k_out, TRUE_K_OUT)


def test_missing_or_out_of_range_rh_breaks_pairs():
    samples = exact_samples(10 * DAY)
    samples[300] = dataclasses.replace(samples[300], rh_in=None)
    samples[500] = dataclasses.replace(samples[500], rh_in=100.5)
    samples[700] = dataclasses.replace(samples[700], rh_in=-0.5)
    assert fit_humidity(samples, NOW).n_samples == 10 * DAY - 1 - 6


def test_out_of_range_psychrometric_pair_is_skipped():
    samples = exact_samples(10 * DAY)
    # Centred with its neighbours' ~64 F, a 500 F dew point is ~282 F, past
    # rh_at's 212 F limit, so both of its pairs are skipped (no ValueError).
    samples[500] = dataclasses.replace(samples[500], dew_out=500.0)
    p = fit_humidity(samples, NOW)
    assert p.n_samples == 10 * DAY - 3
    assert exactly(p.k_out, TRUE_K_OUT)
    assert p.rmse < 1e-9  # and the rollout windows skip them too


def test_unused_fields_do_not_matter():
    samples = exact_samples(10 * DAY)
    samples[100] = dataclasses.replace(samples[100], t_out=math.nan, e_heat=None)
    assert fit_humidity(samples, NOW).n_samples == 10 * DAY - 1


def test_non_finite_and_naive_samples_are_skipped():
    samples = exact_samples(10 * DAY)
    samples[100] = dataclasses.replace(samples[100], t_in=math.nan)
    samples[300] = dataclasses.replace(samples[300], e_dehum=math.inf)
    samples[500] = dataclasses.replace(samples[500], t=samples[500].t.replace(tzinfo=None))
    p = fit_humidity(samples, NOW)
    assert p.n_samples == 10 * DAY - 1 - 6
    assert exactly(p.k_out, TRUE_K_OUT)


def test_pairs_must_be_exactly_one_step_apart():
    samples = exact_samples(10 * DAY)
    shifted = samples[:500] + [
        dataclasses.replace(s, t=s.t + timedelta(microseconds=1)) for s in samples[500:]
    ]
    assert fit_humidity(shifted, NOW).n_samples == 10 * DAY - 2


def test_unsorted_samples_give_the_same_fit():
    samples = make_samples(5 * DAY)
    shuffled = list(samples)
    np.random.default_rng(7).shuffle(shuffled)
    assert fit_humidity(shuffled, NOW) == fit_humidity(samples, NOW)


def test_120_day_fit_is_fast():
    samples = exact_samples(120 * DAY)
    started = time.perf_counter()
    p = fit_humidity(samples, NOW)
    assert time.perf_counter() - started < 1.0
    assert p.n_samples == 120 * DAY - 1


def test_fit_rejects_naive_now_and_bad_unit():
    samples = exact_samples(3 * DAY)
    with pytest.raises(ValueError) as err:
        fit_humidity(samples, datetime(2026, 8, 1))
    assert str(err.value) == "now must be a datetime with a time zone"
    with pytest.raises(ValueError) as err:
        fit_humidity(samples, NOW, unit="K")
    assert str(err.value) == "Unsupported temperature unit: K"


# --- predict_rh -----------------------------------------------------------------


def test_predict_rh_equation():
    p = params()
    target = rh_at(75.0, 65.0, UNIT_F)
    expected = 55.0 + 0.05 * (target - 55.0) - 2.0 * 0.5 - 3.0 * 0.2
    result = predict_rh(p, 55.0, 75.0, 65.0, 0.5, 0.2, UNIT_F)
    assert result == pytest.approx(expected)
    assert type(result) is float


def test_predict_rh_without_params_is_unchanged():
    assert predict_rh(None, 57.5, 75.0, 65.0, 0.5, 0.2, UNIT_F) == 57.5
    assert predict_rh(None, 57.5, 75.0, None, 0.0, 0.0, UNIT_C) == 57.5
    assert type(predict_rh(None, 57, 75.0, None, 0.0, 0.0, UNIT_F)) is float


def test_predict_rh_without_dew_point_drops_outdoor_term():
    result = predict_rh(params(), 55.0, 75.0, None, 0.5, 0.2, UNIT_F)
    assert result == pytest.approx(55.0 - 2.0 * 0.5 - 3.0 * 0.2)


def test_predict_rh_clamps_to_0_100():
    assert predict_rh(params(), 1.0, 75.0, 65.0, 5.0, 5.0, UNIT_F) == 0.0
    assert predict_rh(params(k_cool=50.0), 99.0, 75.0, 65.0, 1.0, 0.0, UNIT_F) == 100.0


def test_predict_rh_celsius():
    target = rh_at(24.0, 18.0, UNIT_C)
    expected = 60.0 + 0.05 * (target - 60.0) - 2.0 * 0.3
    assert predict_rh(params(), 60.0, 24.0, 18.0, 0.3, 0.0, UNIT_C) == pytest.approx(expected)
    # The same air in F gives the same humidity.
    in_f = predict_rh(params(), 60.0, 24.0 * 9 / 5 + 32, 18.0 * 9 / 5 + 32, 0.3, 0.0, UNIT_F)
    assert in_f == pytest.approx(expected)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((math.nan, 75.0, 65.0, 0.0, 0.0), "rh must be a finite number, got nan"),
        ((55.0, None, 65.0, 0.0, 0.0), "t_in must be a finite number, got None"),
        ((55.0, 75.0, "65", 0.0, 0.0), "dew_out must be a finite number, got a value of type str"),
        ((55.0, 75.0, 65.0, True, 0.0), "e_cool must be a finite number, got a value of type bool"),
        ((55.0, 75.0, 65.0, 0.0, np.float64("inf")), "e_dehum must be a finite number, got inf"),
    ],
)
def test_predict_rh_rejects_bad_inputs(args, message):
    for p in (params(), None):
        with pytest.raises(ValueError) as err:
            predict_rh(p, *args, UNIT_F)
        assert str(err.value) == message


def test_predict_rh_rejects_bad_unit_and_out_of_range_temperature():
    with pytest.raises(ValueError) as err:
        predict_rh(params(), 55.0, 75.0, 65.0, 0.0, 0.0, "K")
    assert str(err.value) == "Unsupported temperature unit: K"
    with pytest.raises(ValueError) as err:
        predict_rh(params(), 55.0, 300.0, 65.0, 0.0, 0.0, UNIT_F)
    assert str(err.value) == f"Temperature must be between -148 and 212 {UNIT_F}, got 300 {UNIT_F}"


# --- dehumidifier_should_run ------------------------------------------------------


@pytest.mark.parametrize(
    ("rh", "goal", "price_now", "cheapest", "expected"),
    [
        (61, 55, 0.21, 0.145, True),  # well above goal: runs at any price
        (58, 55, 0.21, 0.145, False),  # a little above goal: waits for cheap power
        (58, 55, 0.145, 0.145, True),  # ... and runs when it is the cheapest
        (60, 55, 0.21, 0.145, False),  # exactly goal + 5 waits too
        (60, 55, 0.145, 0.145, True),
        (60.01, 55, 0.21, 0.145, True),
        (55, 55, 0.10, 0.145, False),  # at goal: never
        (50, 55, 0.10, 0.145, False),
    ],
)
def test_dehumidifier_should_run(rh, goal, price_now, cheapest, expected):
    assert dehumidifier_should_run(rh, goal, price_now, cheapest) is expected


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((math.nan, 55, 0.2, 0.1), "rh must be a finite number, got nan"),
        ((60, None, 0.2, 0.1), "goal must be a finite number, got None"),
        ((60, 55, "0.2", 0.1), "price_now must be a finite number, got a value of type str"),
        ((60, 55, 0.2, math.inf), "cheapest_price_next_6h must be a finite number, got inf"),
    ],
)
def test_dehumidifier_should_run_rejects_bad_inputs(args, message):
    with pytest.raises(ValueError) as err:
        dehumidifier_should_run(*args)
    assert str(err.value) == message


# --- hvac_dehumidify_adjust ---------------------------------------------------------


S_F = defaults_for_unit(UNIT_F)


@pytest.mark.parametrize(
    ("rh", "cooling", "plan_high", "expected"),
    [
        (62, True, 77, (75, True)),  # lowered by the full 2 F
        (62, True, 75, (74, True)),  # stopped at the 74 F floor
        (62, True, 73, (73, True)),  # already below the floor: never raised
        (62, False, 77, (77, False)),  # mild muggy weather: not cooling, no change
        (55, True, 77, (77, False)),  # at goal
        (50, True, 77, (77, False)),
    ],
)
def test_hvac_dehumidify_adjust(rh, cooling, plan_high, expected):
    result = hvac_dehumidify_adjust(rh, 55, cooling, plan_high, S_F)
    assert result == expected
    assert type(result[0]) is float


def test_hvac_dehumidify_adjust_celsius():
    s = defaults_for_unit(UNIT_C)  # floor 23.3 C, max overcool 1.1 C
    high, low_fan = hvac_dehumidify_adjust(62, 55, True, 25.0, s)
    assert high == pytest.approx(23.9)
    assert low_fan is True
    assert hvac_dehumidify_adjust(62, 55, True, 23.8, s) == (23.3, True)


def test_hvac_dehumidify_adjust_accepts_numpy_bool():
    assert hvac_dehumidify_adjust(62, 55, np.True_, 77, S_F) == (75, True)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((math.nan, 55, True, 77), "rh must be a finite number, got nan"),
        ((62, None, True, 77), "goal must be a finite number, got None"),
        ((62, 55, True, math.inf), "plan_high must be a finite number, got inf"),
        ((62, 55, "yes", 77), "cooling_regime must be True or False, got a value of type str"),
        ((62, 55, 1, 77), "cooling_regime must be True or False, got 1"),
    ],
)
def test_hvac_dehumidify_adjust_rejects_bad_inputs(args, message):
    with pytest.raises(ValueError) as err:
        hvac_dehumidify_adjust(*args, S_F)
    assert str(err.value) == message


def test_humidity_params_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        params().k_out = 1.0  # type: ignore[misc]

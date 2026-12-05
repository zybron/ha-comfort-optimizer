"""Tests for the Magnus-formula dew point and relative humidity helpers."""

from __future__ import annotations

import math

import numpy as np
import pytest

from custom_components.comfort_optimizer.core.psychro import dew_point, rh_at


def test_dew_point_celsius_reference():
    assert dew_point(25.0, 50.0, "°C") == pytest.approx(13.9, abs=0.2)


def test_rh_at_fahrenheit_reference():
    assert rh_at(76.0, 60.0, "°F") == pytest.approx(57.5, abs=1.0)


def test_dew_point_above_temperature_clamps_rh_to_100():
    assert rh_at(70, 75, "°F") == 100.0


@pytest.mark.parametrize(
    ("temp", "rh", "unit"),
    [
        (70, 40, "°F"),
        (76, 55, "°F"),
        (85, 80, "°F"),
        (20, 40, "°C"),
        (25, 55, "°C"),
        (30, 80, "°C"),
    ],
)
def test_round_trip_recovers_rh(temp, rh, unit):
    assert rh_at(temp, dew_point(temp, rh, unit), unit) == pytest.approx(rh, abs=0.1)


@pytest.mark.parametrize(
    ("temp", "unit"),
    [(70, "°F"), (85, "°F"), (20, "°C"), (30, "°C")],
)
def test_rh_100_dew_point_equals_temperature(temp, unit):
    assert dew_point(temp, 100.0, unit) == pytest.approx(temp, abs=0.05)


@pytest.mark.parametrize("rh", [0, -5, 100.1, math.nan, math.inf])
def test_dew_point_rejects_rh_out_of_range(rh):
    with pytest.raises(ValueError):
        dew_point(70.0, rh, "°F")


@pytest.mark.parametrize("temp", [math.nan, math.inf, -math.inf])
def test_dew_point_rejects_non_finite_temp(temp):
    with pytest.raises(ValueError):
        dew_point(temp, 50.0, "°F")


@pytest.mark.parametrize("temp", [math.nan, math.inf, -math.inf])
def test_rh_at_rejects_non_finite_temp(temp):
    with pytest.raises(ValueError):
        rh_at(temp, 50.0, "°F")


@pytest.mark.parametrize("dp", [math.nan, math.inf, -math.inf])
def test_rh_at_rejects_non_finite_dew_point(dp):
    with pytest.raises(ValueError):
        rh_at(70.0, dp, "°F")


@pytest.mark.parametrize(
    ("temp", "unit"),
    [
        (-243.12, "°C"),  # Magnus pole: used to raise ZeroDivisionError
        (-600, "°F"),  # below the physical floor
        (-405.616, "°F"),  # equals -243.12 °C, the pole, in F
    ],
)
def test_dew_point_rejects_below_physical_floor(temp, unit):
    with pytest.raises(ValueError):
        dew_point(temp, 50.0, unit)


@pytest.mark.parametrize(
    ("temp", "dp", "unit"),
    [
        (21, -243.12, "°C"),  # dew point at the pole
        (70, -1000, "°F"),  # sign flip used to be hidden by the clamp
        (-405.616, 50, "°F"),  # temp at the pole, in F
    ],
)
def test_rh_at_rejects_below_physical_floor(temp, dp, unit):
    with pytest.raises(ValueError):
        rh_at(temp, dp, unit)


def test_minus_100_c_is_accepted_boundary():
    # -100 °C is -148 °F exactly; the floor is inclusive.
    assert math.isfinite(dew_point(-100.0, 50.0, "°C"))
    assert math.isfinite(dew_point(-148.0, 50.0, "°F"))
    assert 0.0 <= rh_at(-100.0, -100.0, "°C") <= 100.0


def test_lowest_valid_temp_tiny_rh_returns_finite():
    result = dew_point(-148.0, 0.001, "°F")
    assert math.isfinite(result)


@pytest.mark.parametrize(
    ("temp", "rh", "unit"),
    [
        (1e308, 50, "°F"),  # F to C conversion overflows to inf
        (1e20, 100, "°C"),  # gamma rounds to b, so b - gamma == 0
        (100.01, 50, "°C"),  # just above the +100 °C ceiling
        (213, 50, "°F"),  # just above 212 °F, the same ceiling
    ],
)
def test_dew_point_rejects_above_physical_ceiling(temp, rh, unit):
    with pytest.raises(ValueError):
        dew_point(temp, rh, unit)


@pytest.mark.parametrize(
    ("temp", "dp", "unit"),
    [
        (1e308, 50, "°F"),  # temp conversion overflows to inf
        (70, 1e308, "°F"),  # dew point conversion overflows to inf
        (213, 50, "°F"),  # temp above the ceiling
        (70, 100.01, "°C"),  # dew point above the ceiling
    ],
)
def test_rh_at_rejects_above_physical_ceiling(temp, dp, unit):
    with pytest.raises(ValueError):
        rh_at(temp, dp, unit)


def test_subnormal_rh_returns_finite():
    # rh / 100 underflows to 0.0 here, so the log must not divide first.
    assert math.isfinite(dew_point(-100.0, 5e-324, "°C"))


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (lambda: dew_point(100.01, 50, "°C"),
         "Temperature must be between -100 and 100 °C, got 100.01 °C"),
        (lambda: dew_point(213, 50, "°F"),
         "Temperature must be between -148 and 212 °F, got 213 °F"),
        (lambda: dew_point(-100.5, 50, "°C"),
         "Temperature must be between -100 and 100 °C, got -100.5 °C"),
        (lambda: dew_point(-149, 50, "°F"),
         "Temperature must be between -148 and 212 °F, got -149 °F"),
        (lambda: rh_at(70, -100.5, "°C"),
         "Dew point must be between -100 and 100 °C, got -100.5 °C"),
        (lambda: rh_at(70, -149, "°F"),
         "Dew point must be between -148 and 212 °F, got -149 °F"),
        (lambda: rh_at(213, 50, "°F"),
         "Temperature must be between -148 and 212 °F, got 213 °F"),
    ],
)
def test_range_error_message_is_exact(call, expected):
    with pytest.raises(ValueError) as excinfo:
        call()
    assert str(excinfo.value) == expected


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (lambda: dew_point(100.0000001, 50, "°C"),
         "Temperature must be between -100 and 100 °C, got 100.0000001 °C"),
        (lambda: dew_point(-148.0000001, 50, "°F"),
         "Temperature must be between -148 and 212 °F, got -148.0000001 °F"),
        (lambda: rh_at(70, 100.0000001, "°C"),
         "Dew point must be between -100 and 100 °C, got 100.0000001 °C"),
        (lambda: dew_point(212.0000001, 50, "°F"),
         "Temperature must be between -148 and 212 °F, got 212.0000001 °F"),
    ],
)
def test_range_error_message_shows_value_just_past_bound(call, expected):
    with pytest.raises(ValueError) as excinfo:
        call()
    assert str(excinfo.value) == expected


@pytest.mark.parametrize(
    "call",
    [
        lambda: dew_point(np.float64(np.nan), 50.0, "°C"),
        lambda: dew_point(np.float64(np.inf), 50.0, "°C"),
        lambda: dew_point(20.0, np.float64(150.0), "°C"),
        lambda: dew_point(20.0, np.float64(0.0), "°C"),
        lambda: rh_at(np.float64(np.nan), 10.0, "°C"),
        lambda: rh_at(np.float64(np.inf), 10.0, "°C"),
        lambda: rh_at(20.0, np.float64(np.nan), "°C"),
        lambda: rh_at(20.0, np.float64(np.inf), "°C"),
        lambda: rh_at(np.float64(213.0), 50.0, "°F"),
    ],
)
def test_numpy_inputs_in_messages_have_no_numpy_repr(call):
    with pytest.raises(ValueError) as excinfo:
        call()
    assert "np.float64" not in str(excinfo.value)
    assert "float64" not in str(excinfo.value)


def test_numpy_nan_message_is_plain_nan():
    with pytest.raises(ValueError) as excinfo:
        dew_point(np.float64(np.nan), 50.0, "°C")
    assert str(excinfo.value) == "Temperature must be finite, got nan"


def test_range_error_message_formats_numpy_scalar_without_repr():
    with pytest.raises(ValueError) as excinfo:
        dew_point(np.float64(213.0), 50, "°F")
    message = str(excinfo.value)
    assert message == "Temperature must be between -148 and 212 °F, got 213 °F"
    assert "float64" not in message


def test_ceiling_boundary_accepted():
    # 100 °C is 212 °F exactly; the ceiling is inclusive.
    assert math.isfinite(dew_point(100.0, 50.0, "°C"))
    assert math.isfinite(dew_point(212.0, 50.0, "°F"))
    assert math.isfinite(rh_at(212.0, 212.0, "°F"))


def test_rh_at_floor_with_equal_dew_point_is_100():
    assert rh_at(-100.0, -100.0, "°C") == pytest.approx(100.0, abs=1e-9)


def test_rh_at_dew_point_well_below_temp_is_finite_in_range():
    result = rh_at(20.0, -20.0, "°C")
    assert math.isfinite(result)
    assert 0.0 <= result <= 100.0


@pytest.mark.parametrize("unit", ["K", "f", "", "°c"])
def test_unsupported_unit_raises(unit):
    with pytest.raises(ValueError):
        dew_point(25.0, 50.0, unit)
    with pytest.raises(ValueError):
        rh_at(25.0, 10.0, unit)

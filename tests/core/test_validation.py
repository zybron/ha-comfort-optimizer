"""Tests for the shared core validation and formatting helpers."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction

import pytest

from custom_components.comfort_optimizer.core.validation import (
    UNIT_C,
    UNIT_F,
    check_aware,
    check_bool,
    check_finite,
    check_positive_int,
    check_positive_timedelta,
    check_unit,
    describe,
    finite_float,
    fmt_value,
    is_aware,
    is_real_number,
    parse_finite_float,
)


# --- fmt_value ---


def test_fmt_value_shows_full_values_without_numpy_repr():
    np = pytest.importorskip("numpy")
    assert fmt_value(100.0000001) == "100.0000001"
    assert fmt_value(np.float64(0.5)) == "0.5"
    assert fmt_value(float("nan")) == "nan"
    assert fmt_value(-math.inf) == "-inf"


# --- check_unit ---


@pytest.mark.parametrize("unit", [UNIT_F, UNIT_C])
def test_check_unit_accepts_supported_units(unit):
    check_unit(unit)


@pytest.mark.parametrize(
    ("unit", "shown"),
    [
        ("K", "Unsupported temperature unit: K"),
        ("degF", "Unsupported temperature unit: degF"),
        (None, "Unsupported temperature unit: a value of type NoneType"),
        (5, "Unsupported temperature unit: a value of type int"),
        (["°F"], "Unsupported temperature unit: a value of type list"),
        (
            timedelta(1),
            "Unsupported temperature unit: a value of type datetime.timedelta",
        ),
    ],
)
def test_check_unit_message_has_no_repr(unit, shown):
    with pytest.raises(ValueError) as err:
        check_unit(unit)
    assert str(err.value) == shown


# --- is_aware / check_aware ---


def test_is_aware():
    assert is_aware(datetime(2026, 7, 1, tzinfo=UTC))
    assert not is_aware(datetime(2026, 7, 1))


def test_check_aware_returns_the_zone():
    zone = timezone(timedelta(hours=-5))
    assert check_aware(datetime(2026, 7, 1, tzinfo=zone), "start") is zone


@pytest.mark.parametrize("value", [datetime(2026, 7, 1), "2026-07-01T00:00:00+00:00", None])
def test_check_aware_rejects_naive_and_non_datetimes(value):
    with pytest.raises(ValueError, match="^start must be a datetime with a time zone$"):
        check_aware(value, "start")


# --- check_positive_int ---


def test_check_positive_int_returns_an_int():
    np = pytest.importorskip("numpy")
    assert check_positive_int(1, "steps") == 1
    result = check_positive_int(np.int64(16), "steps")
    assert result == 16
    assert type(result) is int


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (0, "0"),
        (-3, "-3"),
        (1.0, "1"),
        (1.5, "1.5"),
        (True, "a value of type bool"),
        (None, "None"),
        ("4", "a value of type str"),
        (Decimal("2"), "2"),
    ],
)
def test_check_positive_int_rejects(value, shown):
    with pytest.raises(ValueError) as err:
        check_positive_int(value, "steps")
    assert str(err.value) == f"steps must be a positive integer, got {shown}"


# --- Numbers ---


@pytest.mark.parametrize("value", [1, 1.5, Decimal("2.5"), Fraction(1, 3), -0.0])
def test_is_real_number_accepts_reals(value):
    assert is_real_number(value)


@pytest.mark.parametrize("value", [True, False, 1j, complex(1, 0), "1", None, [1]])
def test_is_real_number_rejects_others(value):
    assert not is_real_number(value)


def test_is_real_number_rejects_numpy_complex():
    np = pytest.importorskip("numpy")
    assert not is_real_number(np.complex128(1, 0))
    assert is_real_number(np.float64(1.5))


@pytest.mark.parametrize(
    ("value", "expected"),
    [(2, 2.0), (Decimal("0.21"), 0.21), (Fraction(1, 4), 0.25)],
)
def test_finite_float_converts(value, expected):
    assert finite_float(value) == expected


@pytest.mark.parametrize(
    "value",
    [math.nan, math.inf, -math.inf, 10**400, Decimal("1e400"), True, 1j, "1", None],
    ids=["nan", "inf", "-inf", "huge-int", "huge-decimal", "bool", "complex", "str", "none"],
)
def test_finite_float_rejects(value):
    assert finite_float(value) is None


def test_check_finite_returns_a_float():
    assert check_finite(Decimal("0.5"), "x") == 0.5
    assert type(check_finite(2, "x")) is float


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (math.nan, "nan"),
        (-math.inf, "-inf"),
        (None, "None"),
        (True, "a value of type bool"),
        ("1", "a value of type str"),
        (10**400, "a number too large for a float"),
    ],
)
def test_check_finite_rejects(value, shown):
    with pytest.raises(ValueError) as err:
        check_finite(value, "price")
    assert str(err.value) == f"price must be a finite number, got {shown}"


@pytest.mark.parametrize(
    ("value", "expected"),
    [("72", 72.0), (" 72.5 ", 72.5), ("-3", -3.0), (4, 4.0), (Decimal("1.5"), 1.5)],
)
def test_parse_finite_float_accepts_numbers_and_numeric_strings(value, expected):
    assert parse_finite_float(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "unknown", "unavailable", "nan", "inf", "-inf", "1e400", "72 F", None, True, [1], 1j],
)
def test_parse_finite_float_rejects(value):
    assert parse_finite_float(value) is None


# --- describe ---


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.5, "1.5"),
        (-1, "-1"),
        (math.nan, "nan"),
        (Decimal("2.5"), "2.5"),
        pytest.param(10**400, "a number too large for a float", id="huge-int"),
        (Decimal("1e400"), "a number too large for a float"),
        (True, "a value of type bool"),
        ("x", "a value of type str"),
        (None, "None"),
        (1j, "a value of type complex"),
        (timedelta(minutes=30), "0:30:00"),
        (timedelta(minutes=-5), "-1 day, 23:55:00"),
        (datetime(2026, 7, 1), "a value of type datetime.datetime"),
    ],
)
def test_describe(value, expected):
    assert describe(value) == expected


def test_describe_names_numpy_types_with_their_module():
    np = pytest.importorskip("numpy")
    # np.bool_ is not a real number, and must not read as the builtin bool.
    assert describe(np.True_) == "a value of type numpy.bool"
    assert describe(np.complex128(1, 0)) == "a value of type numpy.complex128"
    assert describe(np.float64(1.5)) == "1.5"


# --- check_positive_timedelta ---


def test_check_positive_timedelta_returns_the_value():
    for value in (timedelta(minutes=15), timedelta(microseconds=1)):
        assert check_positive_timedelta(value, "step") is value


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (timedelta(0), "0:00:00"),
        (timedelta(minutes=-5), "-1 day, 23:55:00"),
        (30, "30"),
        (None, "None"),
        ("30 min", "a value of type str"),
        (datetime(2026, 7, 1), "a value of type datetime.datetime"),
    ],
)
def test_check_positive_timedelta_rejects(value, shown):
    with pytest.raises(ValueError) as err:
        check_positive_timedelta(value, "delay")
    assert str(err.value) == f"delay must be a positive timedelta, got {shown}"


# --- check_bool ---


@pytest.mark.parametrize("value", [True, False])
def test_check_bool_returns_the_value(value):
    assert check_bool(value, "flag") is value


@pytest.mark.parametrize(
    ("value", "shown"),
    [(1, "1"), (0, "0"), (None, "None"), ("on", "a value of type str"), (1.0, "1")],
)
def test_check_bool_rejects(value, shown):
    with pytest.raises(ValueError) as err:
        check_bool(value, "flag")
    assert str(err.value) == f"flag must be True or False, got {shown}"


def test_check_bool_accepts_numpy_bool_as_a_builtin_bool():
    np = pytest.importorskip("numpy")
    for value, expected in ((np.True_, True), (np.False_, False)):
        result = check_bool(value, "flag")
        assert result is expected


def test_check_bool_names_other_numpy_types_with_their_module():
    np = pytest.importorskip("numpy")
    with pytest.raises(ValueError) as err:
        check_bool(np.str_("on"), "flag")
    assert str(err.value) == (
        "flag must be True or False, got a value of type numpy.str_"
    )
    with pytest.raises(ValueError) as err:
        check_bool(np.int64(1), "flag")
    assert str(err.value) == "flag must be True or False, got 1"

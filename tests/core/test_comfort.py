"""Tests for core comfort settings, defaults, overrides and limits."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from custom_components.comfort_optimizer.core.comfort import (
    defaults_for_unit,
    in_window,
    limits_at,
    resolve_settings,
    temp_delta,
)
from custom_components.comfort_optimizer.core.types import ComfortLimits

TZ = ZoneInfo("America/New_York")


def dt(s: str) -> datetime:
    """Parse "YYYY-MM-DD HH:MM" as an aware datetime in America/New_York."""
    return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)


def test_limits_awake_and_asleep():
    s = defaults_for_unit("°F")
    assert limits_at(s, dt("2026-12-02 22:59")) == ComfortLimits(70, 78, 55)
    assert limits_at(s, dt("2026-12-02 23:00")).min_temp == 67
    assert limits_at(s, dt("2026-12-03 05:59")).min_temp == 67
    assert limits_at(s, dt("2026-12-03 06:00")).min_temp == 70


def test_unoccupied_limits():
    s = defaults_for_unit("°F")
    assert limits_at(s, dt("2026-12-02 12:00"), occupied=False) == ComfortLimits(64, 82, 60)


def test_celsius_defaults():
    c = defaults_for_unit("°C")
    assert (c.max_temp, c.min_temp_awake, c.min_temp_asleep) == (25.6, 21.1, 19.4)
    assert c.dehum_max_overcool == 1.1


def test_zone_override_inherits_blank():
    s = resolve_settings(defaults_for_unit("°F"), {"max_temp": 76, "min_temp_awake": None})
    assert (s.max_temp, s.min_temp_awake) == (76, 70)
    with pytest.raises(ValueError):
        resolve_settings(defaults_for_unit("°F"), {"nope": 1})


def test_dst_fall_back_sleep_window():  # Review Focus 2
    tz = ZoneInfo("America/New_York")
    t = datetime(2026, 11, 1, 1, 30, tzinfo=tz, fold=1)
    assert in_window(t, time(23,0), time(6,0))


# --- Fix round 1: extra coverage ---


@pytest.mark.parametrize(
    ("clock", "expected"),
    [("08:59", False), ("09:00", True), ("16:59", True), ("17:00", False)],
)
def test_in_window_same_day(clock, expected):
    assert in_window(dt(f"2026-12-02 {clock}"), time(9, 0), time(17, 0)) is expected


def test_in_window_start_equals_end_is_empty():
    for clock in ("00:00", "09:00", "12:00", "23:59"):
        assert in_window(dt(f"2026-12-02 {clock}"), time(9, 0), time(9, 0)) is False


def test_dst_fall_back_first_occurrence():  # Review Focus 2
    t = datetime(2026, 11, 1, 1, 30, tzinfo=TZ, fold=0)
    assert in_window(t, time(23, 0), time(6, 0))


def test_dst_spring_forward_nonexistent_time_uses_wall_clock():  # Review Focus 2
    # 02:30 does not exist on 2026-03-08 in New York; the wall-clock reading is used.
    t = datetime(2026, 3, 8, 2, 30, tzinfo=TZ)
    assert in_window(t, time(23, 0), time(6, 0))
    assert in_window(t, time(2, 0), time(3, 0))
    assert not in_window(t, time(3, 0), time(4, 0))
    assert limits_at(defaults_for_unit("°F"), t).min_temp == 67


def test_temp_delta():
    assert temp_delta("°F", 2.0) == 2.0
    assert temp_delta("°F", 1.5) == 1.5
    assert temp_delta("°C", 2.0) == 1.1
    assert temp_delta("°C", 1.5) == 0.8
    assert temp_delta("°C", 0.5) == 0.3


@pytest.mark.parametrize("unit", ["F", "C", "K", "", "degF"])
def test_unsupported_unit_raises(unit):
    with pytest.raises(ValueError):
        temp_delta(unit, 1.0)
    with pytest.raises(ValueError):
        defaults_for_unit(unit)


def test_celsius_defaults_other_temperatures():
    c = defaults_for_unit("°C")
    assert (c.unocc_max_temp, c.unocc_min_temp) == (27.8, 17.8)
    assert (c.precondition_limit, c.dehum_cool_floor) == (23.3, 23.3)
    assert (c.humidity_goal, c.unocc_humidity_goal) == (55, 60)
    assert (c.sleep_start, c.sleep_end) == (time(23, 0), time(6, 0))
    assert (c.quiet_start, c.quiet_end) == (time(22, 0), time(7, 0))


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_temp": "76"},
        {"max_temp": True},
        {"min_temp_awake": False},
        {"dehum_max_overcool": [1]},
        {"humidity_goal": "55"},
        {"unocc_humidity_goal": True},
        {"precondition_limit": float("nan")},
        {"dehum_cool_floor": float("inf")},
    ],
)
def test_resolve_rejects_non_numeric(overrides):
    with pytest.raises(ValueError):
        resolve_settings(defaults_for_unit("°F"), overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"sleep_start": "23:00"},
        {"sleep_end": 6},
        {"quiet_start": datetime(2026, 12, 2, 22, 0)},
        {"quiet_end": 7.0},
    ],
)
def test_resolve_rejects_non_time(overrides):
    with pytest.raises(ValueError):
        resolve_settings(defaults_for_unit("°F"), overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_temp_awake": 79},
        {"min_temp_asleep": 79},
        {"max_temp": 69},
        {"unocc_min_temp": 83},
        {"unocc_max_temp": 63},
    ],
)
def test_resolve_rejects_min_above_max(overrides):
    with pytest.raises(ValueError):
        resolve_settings(defaults_for_unit("°F"), overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"humidity_goal": -1},
        {"humidity_goal": 100.5},
        {"unocc_humidity_goal": 101},
    ],
)
def test_resolve_rejects_humidity_out_of_range(overrides):
    with pytest.raises(ValueError):
        resolve_settings(defaults_for_unit("°F"), overrides)


def test_resolve_accepts_valid_edges():
    s = resolve_settings(
        defaults_for_unit("°F"),
        {
            "min_temp_awake": 78,
            "min_temp_asleep": 78.0,
            "humidity_goal": 0,
            "unocc_humidity_goal": 100,
            "sleep_start": time(22, 30),
        },
    )
    assert (s.min_temp_awake, s.min_temp_asleep, s.max_temp) == (78, 78.0, 78)
    assert (s.humidity_goal, s.unocc_humidity_goal) == (0, 100)
    assert s.sleep_start == time(22, 30)


@pytest.mark.parametrize("unit", ["°F", "°C"])
def test_shipped_defaults_pass_validation(unit):
    assert resolve_settings(defaults_for_unit(unit), {}) == defaults_for_unit(unit)


def _np():
    return pytest.importorskip("numpy")


@pytest.mark.parametrize(
    ("key", "make_value", "expected"),
    [
        ("max_temp", lambda: _np().float64("nan"), "max_temp must be a finite number, got nan"),
        ("max_temp", lambda: Decimal("nan"), "max_temp must be a finite number, got nan"),
        (
            "max_temp",
            lambda: _np().complex128(72, 0),
            "max_temp must be a finite number, got a value of type numpy.complex128",
        ),
        ("sleep_start", lambda: "23:00", "sleep_start must be a time, got a value of type str"),
        ("sleep_start", lambda: _np().float64(23.0), "sleep_start must be a time, got 23"),
    ],
    ids=["numpy-nan", "decimal-nan", "numpy-complex", "str-time", "numpy-time"],
)
def test_bad_override_messages_show_no_repr(key, make_value, expected):
    with pytest.raises(ValueError) as err:
        resolve_settings(defaults_for_unit("°F"), {key: make_value()})
    message = str(err.value)
    assert message == expected
    assert "np." not in message and "Decimal(" not in message and "'" not in message


@pytest.mark.parametrize(
    "make_value",
    [lambda: Decimal("72"), lambda: Fraction(144, 2), lambda: _np().float64(72), lambda: 72],
    ids=["decimal", "fraction", "numpy", "int"],
)
def test_real_number_override_is_stored_as_float(make_value):
    s = resolve_settings(defaults_for_unit("°F"), {"max_temp": make_value()})
    assert s.max_temp == 72.0
    assert type(s.max_temp) is float


@pytest.mark.parametrize(
    ("value", "shown"),
    [
        (Decimal("NaN"), "nan"),
        (Decimal("Infinity"), "inf"),
        (Decimal("-Infinity"), "-inf"),
        (Decimal("1e400"), "a number too large for a float"),
    ],
    ids=["nan", "inf", "-inf", "huge"],
)
def test_non_finite_decimal_override_is_rejected_without_repr(value, shown):
    with pytest.raises(ValueError) as err:
        resolve_settings(defaults_for_unit("°F"), {"max_temp": value})
    assert str(err.value) == f"max_temp must be a finite number, got {shown}"
    assert "Decimal(" not in str(err.value)


def test_inconsistent_limits_message_shows_plain_values():
    with pytest.raises(ValueError) as err:
        resolve_settings(defaults_for_unit("°F"), {"min_temp_awake": 80})
    assert str(err.value) == "min_temp_awake (80) is above max_temp (78)"


def test_humidity_goal_out_of_range_message_shows_plain_value():
    with pytest.raises(ValueError) as err:
        resolve_settings(defaults_for_unit("°F"), {"humidity_goal": 120})
    assert str(err.value) == "humidity_goal must be between 0 and 100, got 120"

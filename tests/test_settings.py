"""Tests for the stored-config helpers in settings.py."""

from __future__ import annotations

from datetime import time

import pytest
from homeassistant.const import UnitOfTemperature

from custom_components.comfort_optimizer.core.comfort import defaults_for_unit
from custom_components.comfort_optimizer.core.types import RatePeriod
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from custom_components.comfort_optimizer.settings import (
    comfort_values,
    core_unit,
    home_settings,
    rate_periods,
    time_str,
    zone_settings,
)


def test_core_unit() -> None:
    assert core_unit(UnitOfTemperature.FAHRENHEIT) == UNIT_F
    assert core_unit(UnitOfTemperature.CELSIUS) == UNIT_C
    with pytest.raises(ValueError, match="Unsupported temperature unit"):
        core_unit(UnitOfTemperature.KELVIN)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("18:00", "18:00:00"),
        ("18:00:30", "18:00:30"),
        (" 07:05 ", "07:05:00"),
        (time(23, 0), "23:00:00"),
        (time(6, 0, 0, 500), "06:00:00"),
    ],
)
def test_time_str(value: str | time, expected: str) -> None:
    assert time_str(value) == expected


@pytest.mark.parametrize("value", ["", "25:00", "noon", 1800])
def test_time_str_invalid(value: object) -> None:
    with pytest.raises(ValueError, match="Invalid time"):
        time_str(value)  # type: ignore[arg-type]


def test_comfort_values_skips_none_and_other_keys() -> None:
    assert comfort_values(
        {"max_temp": 77, "sleep_start": "22:30:00", "min_temp_awake": None, "x": 1}
    ) == {"max_temp": 77, "sleep_start": time(22, 30)}


def test_home_settings() -> None:
    s = home_settings({"max_temp": 25, "quiet_end": "06:30:00"}, UNIT_C)

    assert s.max_temp == 25
    assert s.quiet_end == time(6, 30)
    assert s.min_temp_awake == defaults_for_unit(UNIT_C).min_temp_awake


def test_home_settings_invalid() -> None:
    with pytest.raises(ValueError, match="above"):
        home_settings({"min_temp_awake": 80}, UNIT_F)


def test_zone_settings() -> None:
    home = home_settings({}, UNIT_F)

    s = zone_settings(home, {"max_temp": 76, "sleep_end": "07:00:00"})

    assert s.max_temp == 76
    assert s.sleep_end == time(7, 0)
    assert s.min_temp_asleep == home.min_temp_asleep
    with pytest.raises(ValueError):
        zone_settings(home, {"min_temp_awake": 79})


def test_rate_periods() -> None:
    stored = [
        {
            "name": "Peak",
            "price": 0.21,
            "weekdays": [0, 1, 2, 3, 4],
            "start": "18:00:00",
            "end": "21:00:00",
            "date_from": [6, 1],
            "date_to": [9, 30],
        },
        {
            "name": "Night",
            "price": 0.1,
            "weekdays": [5, 6],
            "start": "23:00:00",
            "end": "06:00:00",
            "date_from": None,
            "date_to": None,
        },
    ]

    assert rate_periods(stored) == [
        RatePeriod(
            name="Peak",
            price=0.21,
            weekdays=frozenset({0, 1, 2, 3, 4}),
            start=time(18, 0),
            end=time(21, 0),
            date_from=(6, 1),
            date_to=(9, 30),
        ),
        RatePeriod(
            name="Night",
            price=0.1,
            weekdays=frozenset({5, 6}),
            start=time(23, 0),
            end=time(6, 0),
        ),
    ]

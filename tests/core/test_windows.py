"""Tests for the window advice, the close conditions and the window machine."""

from __future__ import annotations

import dataclasses
import inspect
import json
import random
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from custom_components.comfort_optimizer.core import windows
from custom_components.comfort_optimizer.core.comfort import defaults_for_unit
from custom_components.comfort_optimizer.core.psychro import dew_point as psychro_dew_point
from custom_components.comfort_optimizer.core.psychro import rh_at
from custom_components.comfort_optimizer.core.types import (
    ComfortLimits,
    ForecastPoint,
    ZoneSnapshot,
)
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from custom_components.comfort_optimizer.core.windows import (
    CLOSE_HUMIDITY_UNKNOWN,
    CLOSE_INDOOR_HUMID,
    CLOSE_NEAR_LIMIT,
    CLOSE_NO_FORECAST,
    CLOSE_NO_HELP,
    CLOSE_RAIN,
    CLOSE_TOO_HUMID,
    FORECAST_MAX_AGE,
    NOTIFY_CLOSE_NAME,
    NOTIFY_FORGOTTEN,
    NOTIFY_OPEN,
    PAUSE_HVAC,
    REASON_AQI_POOR,
    REASON_AQI_UNKNOWN,
    REASON_COOL,
    REASON_COOL_AND_WARM,
    REASON_HUMIDITY_UNKNOWN,
    REASON_NO_FORECAST,
    REASON_NO_HELP,
    REASON_NOBODY_HOME,
    REASON_QUIET,
    REASON_RAIN,
    REASON_TOO_HUMID,
    REASON_TOWARD_LIMIT,
    REASON_WARM,
    RESUME_HVAC,
    WindowMachine,
    close_reason,
    notify_close,
    open_favorable,
)

NY = ZoneInfo("America/New_York")
S = defaults_for_unit(UNIT_F)
# Default settings without quiet hours (an empty window), for night tests.
S_NO_QUIET = dataclasses.replace(S, quiet_start=time(0, 0), quiet_end=time(0, 0))
LIMITS = ComfortLimits(70.0, 78.0, 55.0)
EVENING = datetime(2026, 10, 15, 18, 0, tzinfo=NY)
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)


def _point(t, temp, dew=50.0, humidity=None, pop=0.0, precip=0.0):
    return ForecastPoint(t, temp, dew, humidity, pop, precip)


def _forecast(start, temps, step=HOUR, **kwargs):
    """Points every `step` (real time) from `start`, one per temperature."""
    start_utc = start.astimezone(UTC)
    return [
        _point((start_utc + i * step).astimezone(start.tzinfo), temp, **kwargs)
        for i, temp in enumerate(temps)
    ]


def _zone(t_in=77.0, regime="cool", rh_in=45.0, limits=LIMITS, zone_id="zone_a"):
    return ZoneSnapshot(zone_id, t_in, rh_in, limits, regime)


# A dry, mild evening: 74, 73, 72 F over the next 2 hours (20:00 is the end).
COOL_EVENING = _forecast(EVENING, [74.0, 73.0, 72.0, 71.5])


def _favorable(
    now=EVENING,
    forecast=COOL_EVENING,
    zones=None,
    s=S,
    unit=UNIT_F,
    aqi_good=True,
    anyone_home=True,
):
    zones = [_zone()] if zones is None else zones
    return open_favorable(now, forecast, zones, s, unit, aqi_good, anyone_home)


# --- reason constants ---------------------------------------------------------

ALL_REASONS = {
    "REASON_QUIET": "quiet hours",
    "REASON_NOBODY_HOME": "nobody is home",
    "REASON_NO_FORECAST": "no forecast",
    "REASON_RAIN": "rain is forecast in the next 2 hours",
    "REASON_AQI_UNKNOWN": "air quality unknown",
    "REASON_AQI_POOR": "air quality is poor",
    "REASON_HUMIDITY_UNKNOWN": "outdoor humidity unknown",
    "REASON_TOO_HUMID": "outdoor air is too humid",
    "REASON_TOWARD_LIMIT": "outdoor air would push a zone toward a limit",
    "REASON_NO_HELP": "outdoor air would not help",
    "REASON_COOL": "outdoor air can cool the house",
    "REASON_WARM": "outdoor air can warm the house",
    "REASON_COOL_AND_WARM": "outdoor air can cool some zones and warm others",
    "CLOSE_NO_FORECAST": "no forecast",
    "CLOSE_RAIN": "rain is forecast within 30 minutes",
    "CLOSE_NEAR_LIMIT": "a zone is near a comfort limit",
    "CLOSE_INDOOR_HUMID": "indoor humidity is too high",
    "CLOSE_NO_HELP": "outdoor air no longer helps",
    "CLOSE_TOO_HUMID": "outdoor air is too humid",
    "CLOSE_HUMIDITY_UNKNOWN": "outdoor humidity unknown",
}


@pytest.mark.parametrize(("name", "text"), sorted(ALL_REASONS.items()))
def test_reason_strings_are_pinned_and_ascii(name, text):
    value = getattr(windows, name)
    assert value == text
    assert value.isascii()


def test_humidity_reasons_mention_humidity():
    for reason in (
        REASON_TOO_HUMID,
        REASON_HUMIDITY_UNKNOWN,
        CLOSE_TOO_HUMID,
        CLOSE_HUMIDITY_UNKNOWN,
        CLOSE_INDOOR_HUMID,
    ):
        assert "humid" in reason


def test_action_constants():
    assert NOTIFY_OPEN == ("notify_open",)
    assert NOTIFY_FORGOTTEN == ("notify_forgotten",)
    assert PAUSE_HVAC == ("pause_hvac",)
    assert RESUME_HVAC == ("resume_hvac",)
    assert NOTIFY_CLOSE_NAME == "notify_close"
    assert notify_close(2) == ("notify_close", 2)


# --- open_favorable: the brief's cases -----------------------------------------


def test_dry_cool_evening_with_cooling_regime_is_favorable():
    assert _favorable() == (True, REASON_COOL)


def test_dew_point_70_at_indoor_76_is_not_favorable():
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=70.0)
    favorable, reason = _favorable(forecast=forecast, zones=[_zone(t_in=76.0)])
    assert favorable is False
    assert reason == REASON_TOO_HUMID
    assert "humid" in reason


def test_rain_40_percent_within_2_hours_is_not_favorable():
    forecast = list(COOL_EVENING)
    forecast[1] = dataclasses.replace(forecast[1], precip_probability=40.0)
    assert _favorable(forecast=forecast) == (False, REASON_RAIN)


def test_quiet_hours_at_2230_is_not_favorable():
    now = EVENING.replace(hour=22, minute=30)
    forecast = _forecast(now, [74.0, 73.0, 72.0])
    assert _favorable(now=now, forecast=forecast) == (False, REASON_QUIET)


def test_nobody_home_is_not_favorable():
    assert _favorable(anyone_home=False) == (False, REASON_NOBODY_HOME)


# --- open_favorable: quiet hours ------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "minute", "quiet"),
    [(21, 59, False), (22, 0, True), (3, 0, True), (6, 59, True), (7, 0, False)],
)
def test_quiet_hours_boundaries(hour, minute, quiet):
    now = EVENING.replace(hour=hour, minute=minute)
    forecast = _forecast(now, [74.0, 73.0, 72.0])
    result = _favorable(now=now, forecast=forecast)
    assert result == ((False, REASON_QUIET) if quiet else (True, REASON_COOL))


def test_quiet_hours_follow_the_settings():
    s = dataclasses.replace(S, quiet_start=time(17, 0), quiet_end=time(19, 0))
    assert _favorable(s=s) == (False, REASON_QUIET)


# --- open_favorable: the forecast window (R10.1) --------------------------------


def test_no_forecast_is_not_favorable():
    assert _favorable(forecast=[]) == (False, REASON_NO_FORECAST)


def test_no_point_covering_now_is_not_favorable():
    forecast = _forecast(EVENING + MIN, [74.0, 73.0, 72.0])
    assert _favorable(forecast=forecast) == (False, REASON_NO_FORECAST)


def test_covering_point_alone_is_enough():
    assert _favorable(forecast=[_point(EVENING - 30 * MIN, 74.0)]) == (
        True,
        REASON_COOL,
    )


def test_forecast_max_age_is_90_minutes():
    assert FORECAST_MAX_AGE == timedelta(minutes=90)


@pytest.mark.parametrize(("age", "fresh"), [(89, True), (90, True), (91, False)])
def test_covering_point_must_be_at_most_90_minutes_old(age, fresh):
    forecast = [_point(EVENING - age * MIN, 74.0)]
    expected = (True, REASON_COOL) if fresh else (False, REASON_NO_FORECAST)
    assert _favorable(forecast=forecast) == expected
    # Later points do not make a stale covering point usable.
    forecast.append(_point(EVENING + HOUR, 74.0))
    assert _favorable(forecast=forecast) == expected


def test_day_old_last_point_is_no_forecast():
    forecast = _forecast(EVENING - timedelta(days=1, hours=2), [74.0, 74.0, 74.0])
    assert _favorable(forecast=forecast) == (False, REASON_NO_FORECAST)
    assert _close(forecast=forecast) == CLOSE_NO_FORECAST


def test_freshness_is_measured_in_real_time_across_fall_back():
    # now = 01:30 EST (06:30 UTC). 01:15 EDT (05:15 UTC) is 75 real minutes
    # old; 00:50 EDT (04:50 UTC) is 100 minutes old although it reads only
    # 40 minutes earlier on the wall clock.
    now = datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=NY)
    fresh = [_point(datetime(2026, 11, 1, 1, 15, tzinfo=NY), 74.0)]
    stale = [_point(datetime(2026, 11, 1, 0, 50, tzinfo=NY), 74.0)]
    assert _favorable(now=now, forecast=fresh, s=S_NO_QUIET) == (True, REASON_COOL)
    assert _favorable(now=now, forecast=stale, s=S_NO_QUIET) == (
        False,
        REASON_NO_FORECAST,
    )


def test_only_the_latest_point_at_or_before_now_counts():
    # The 17:00 point is humid, but the 17:30 point covers 18:00.
    forecast = [
        _point(EVENING - HOUR, 74.0, dew=70.0),
        _point(EVENING - 30 * MIN, 74.0),
        _point(EVENING + HOUR, 73.0),
    ]
    assert _favorable(forecast=forecast) == (True, REASON_COOL)


def test_point_at_now_plus_2_hours_is_outside_the_window():
    forecast = list(COOL_EVENING[:2]) + [
        _point(EVENING + 2 * HOUR, 74.0, pop=90.0, precip=3.0)
    ]
    assert _favorable(forecast=forecast) == (True, REASON_COOL)
    forecast[-1] = dataclasses.replace(forecast[-1], t=EVENING + 2 * HOUR - MIN)
    assert _favorable(forecast=forecast) == (False, REASON_RAIN)


def test_unsorted_forecast_is_sorted():
    forecast = list(reversed(COOL_EVENING))
    assert _favorable(forecast=forecast) == (True, REASON_COOL)


def test_every_point_in_the_window_must_qualify():
    # Only the last in-window point (19:00 + 59 min) fails to help.
    forecast = list(COOL_EVENING[:2]) + [_point(EVENING + 119 * MIN, 76.5)]
    assert _favorable(forecast=forecast) == (False, REASON_NO_HELP)


def test_non_finite_temperature_in_the_window_means_no_forecast():
    forecast = list(COOL_EVENING)
    forecast[1] = dataclasses.replace(forecast[1], temp=float("nan"))
    assert _favorable(forecast=forecast) == (False, REASON_NO_FORECAST)
    # Outside the window it does not matter.
    forecast = list(COOL_EVENING)
    forecast[3] = dataclasses.replace(forecast[3], temp=float("inf"))
    assert _favorable(forecast=forecast) == (True, REASON_COOL)


def test_forecast_window_is_measured_in_real_time_across_fall_back():
    # 2026-11-01 01:30 EDT (05:30 UTC). Two real hours later is 07:30 UTC,
    # which reads 02:30 EST; wall-clock math would reach 03:30 EST.
    now = datetime(2026, 11, 1, 1, 30, tzinfo=NY)
    assert now.utcoffset() == timedelta(hours=-4)
    base = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)
    points = [_point((base + i * HOUR).astimezone(NY), 74.0) for i in range(4)]
    # 08:00 UTC = 03:00 EST: outside the real 2-hour window.
    points[3] = dataclasses.replace(points[3], precip_probability=80.0)
    assert _favorable(now=now, forecast=points, s=S_NO_QUIET) == (True, REASON_COOL)
    # 07:00 UTC = 02:00 EST: inside it.
    points[2] = dataclasses.replace(points[2], precip_probability=80.0)
    assert _favorable(now=now, forecast=points, s=S_NO_QUIET) == (False, REASON_RAIN)


def test_covering_point_found_in_real_time_across_fall_back():
    # now = 01:30 EST (second pass, 06:30 UTC). A point at 01:45 EDT (05:45
    # UTC) covers now; by wall clock it would read as being in the future.
    now = datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=NY)
    assert now.utcoffset() == timedelta(hours=-5)
    covering = _point(datetime(2026, 11, 1, 1, 45, tzinfo=NY), 74.0)
    assert _favorable(now=now, forecast=[covering], s=S_NO_QUIET) == (
        True,
        REASON_COOL,
    )


# --- open_favorable: rain -------------------------------------------------------


@pytest.mark.parametrize(
    ("pop", "precip", "rain"),
    [
        (29.9, 0.0, False),
        (30.0, 0.0, True),
        (0.0, 0.01, True),
        (None, None, False),
        (None, 0.0, False),
        (0.0, None, False),
        (float("nan"), float("nan"), False),
        (None, 0.2, True),
    ],
)
def test_rain_thresholds(pop, precip, rain):
    forecast = list(COOL_EVENING)
    forecast[0] = dataclasses.replace(
        forecast[0], precip_probability=pop, precipitation=precip
    )
    expected = (False, REASON_RAIN) if rain else (True, REASON_COOL)
    assert _favorable(forecast=forecast) == expected


# --- open_favorable: air quality (R10.4) ----------------------------------------


def test_air_quality():
    assert _favorable(aqi_good=None) == (False, REASON_AQI_UNKNOWN)
    assert _favorable(aqi_good=False) == (False, REASON_AQI_POOR)
    assert _favorable(aqi_good=np.True_) == (True, REASON_COOL)


# --- open_favorable: humidity (R10.2) -------------------------------------------


def test_dew_point_derived_from_humidity():
    # 74 F at 40 % RH has a dew point near 48 F: dry enough.
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=None, humidity=40.0)
    assert _favorable(forecast=forecast) == (True, REASON_COOL)
    # 74 F at 90 % RH: too humid.
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=None, humidity=90.0)
    assert _favorable(forecast=forecast) == (False, REASON_TOO_HUMID)


def test_dew_point_wins_over_humidity():
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=50.0, humidity=99.0)
    assert _favorable(forecast=forecast) == (True, REASON_COOL)


@pytest.mark.parametrize("humidity", [None, 0.0, 120.0, float("nan")])
def test_unknown_outdoor_humidity(humidity):
    forecast = list(COOL_EVENING)
    forecast[1] = dataclasses.replace(forecast[1], dew_point=None, humidity=humidity)
    assert _favorable(forecast=forecast) == (False, REASON_HUMIDITY_UNKNOWN)


@pytest.mark.parametrize("dew", [-200.0, 500.0])
def test_dew_point_out_of_range_is_unknown_humidity(dew):
    # Outside the formula's range rh_at raises: humidity unknown, not humid.
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=dew)
    assert _favorable(forecast=forecast) == (False, REASON_HUMIDITY_UNKNOWN)


def test_no_zones_reports_no_help_even_with_unknown_humidity():
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=None, humidity=None)
    assert _favorable(forecast=forecast, zones=[]) == (False, REASON_NO_HELP)


def test_dryness_uses_each_zones_own_goal_and_temperature():
    dew = 55.0
    t_in = 77.0
    rh = rh_at(t_in, dew, UNIT_F)
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=dew)
    at_goal = ComfortLimits(70.0, 78.0, rh)
    assert _favorable(forecast=forecast, zones=[_zone(limits=at_goal)]) == (
        True,
        REASON_COOL,
    )
    below_goal = ComfortLimits(70.0, 78.0, rh - 0.01)
    zones = [
        _zone(limits=at_goal),
        _zone(limits=below_goal, regime="idle", zone_id="zone_b"),
    ]
    assert _favorable(forecast=forecast, zones=zones) == (False, REASON_TOO_HUMID)
    # A cooler zone sees a higher RH from the same dew point.
    zones = [
        _zone(limits=at_goal),
        _zone(t_in=76.9, limits=at_goal, regime="idle", zone_id="zone_b"),
    ]
    assert _favorable(forecast=forecast, zones=zones) == (False, REASON_TOO_HUMID)


# --- open_favorable: helps the house (R10.3) ------------------------------------


def test_heating_regime_helped_by_warm_air():
    zone = _zone(t_in=71.5, regime="heat")
    forecast = _forecast(EVENING, [74.0, 72.5, 60.0])  # 20:00 is outside
    assert _favorable(forecast=forecast, zones=[zone]) == (True, REASON_WARM)
    forecast = _forecast(EVENING, [74.0, 72.4])
    assert _favorable(forecast=forecast, zones=[zone]) == (False, REASON_NO_HELP)


def test_cooling_needs_outdoor_at_least_one_degree_below_indoor():
    forecast = _forecast(EVENING, [76.0, 76.0])
    assert _favorable(forecast=forecast, zones=[_zone(t_in=77.0)]) == (
        True,
        REASON_COOL,
    )
    forecast = _forecast(EVENING, [76.1, 76.0])
    assert _favorable(forecast=forecast, zones=[_zone(t_in=77.0)]) == (
        False,
        REASON_NO_HELP,
    )


def test_idle_zone_alone_does_not_help():
    assert _favorable(zones=[_zone(regime="idle")]) == (False, REASON_NO_HELP)


def test_no_zones_does_not_help():
    assert _favorable(zones=[]) == (False, REASON_NO_HELP)


def test_one_helped_zone_is_enough():
    zones = [_zone(regime="idle", zone_id="zone_b"), _zone()]
    assert _favorable(zones=zones) == (True, REASON_COOL)


def test_cool_and_warm_zones():
    zones = [_zone(), _zone(t_in=72.0, regime="heat", zone_id="zone_b")]
    forecast = _forecast(EVENING, [74.0, 73.5, 73.0])
    assert _favorable(forecast=forecast, zones=zones) == (True, REASON_COOL_AND_WARM)


@pytest.mark.parametrize(
    ("temp", "ok"),
    [(70.9, False), (71.0, True), (77.0, True), (77.1, False)],
)
def test_outdoor_band_is_min_plus_1_to_max_minus_1(temp, ok):
    # zone_b is idle with its own limits; the band applies to every zone.
    zones = [_zone(t_in=78.5), _zone(regime="idle", zone_id="zone_b")]
    forecast = _forecast(EVENING, [temp])
    expected = (True, REASON_COOL) if ok else (False, REASON_TOWARD_LIMIT)
    assert _favorable(forecast=forecast, zones=zones) == expected


def test_band_failure_beats_no_help():
    zone = _zone(regime="idle")
    forecast = _forecast(EVENING, [70.0])
    assert _favorable(forecast=forecast, zones=[zone]) == (False, REASON_TOWARD_LIMIT)


def test_celsius_thresholds_use_temp_delta():
    # temp_delta(UNIT_C, 1.0) == 0.6.
    limits = ComfortLimits(21.0, 26.0, 55.0)
    zone = _zone(t_in=25.0, limits=limits)
    ok = _forecast(EVENING, [24.4], dew=10.0)
    no_help = _forecast(EVENING, [24.5], dew=10.0)
    too_cold = _forecast(EVENING, [21.5], dew=10.0)
    assert _favorable(forecast=ok, zones=[zone], unit=UNIT_C) == (True, REASON_COOL)
    assert _favorable(forecast=no_help, zones=[zone], unit=UNIT_C) == (
        False,
        REASON_NO_HELP,
    )
    assert _favorable(forecast=too_cold, zones=[zone], unit=UNIT_C) == (
        False,
        REASON_TOWARD_LIMIT,
    )


# --- open_favorable: reason order (R10.6) ---------------------------------------


def test_reason_order():
    night = EVENING.replace(hour=23)
    wet_humid_warm = _forecast(night, [80.0, 80.0], dew=70.0, pop=90.0)
    args = dict(now=night, forecast=wet_humid_warm, aqi_good=None, anyone_home=False)
    assert _favorable(**args) == (False, REASON_QUIET)
    args["s"] = S_NO_QUIET
    assert _favorable(**args) == (False, REASON_NOBODY_HOME)
    args["anyone_home"] = True
    assert _favorable(**(args | {"forecast": []})) == (False, REASON_NO_FORECAST)
    assert _favorable(**args) == (False, REASON_RAIN)
    args["forecast"] = _forecast(night, [80.0, 80.0], dew=70.0)
    assert _favorable(**args) == (False, REASON_AQI_UNKNOWN)
    args["aqi_good"] = True
    assert _favorable(**args) == (False, REASON_TOO_HUMID)
    args["forecast"] = _forecast(night, [80.0, 80.0])
    assert _favorable(**args) == (False, REASON_TOWARD_LIMIT)
    args["forecast"] = _forecast(night, [76.5, 76.5])
    assert _favorable(**args) == (False, REASON_NO_HELP)


def test_unknown_humidity_beats_too_humid():
    forecast = _forecast(EVENING, [74.0, 73.0, 72.0], dew=70.0)
    forecast[1] = dataclasses.replace(forecast[1], dew_point=None)
    assert _favorable(forecast=forecast) == (False, REASON_HUMIDITY_UNKNOWN)


# --- open_favorable: validation -------------------------------------------------


def test_open_favorable_validation():
    with pytest.raises(ValueError, match="now"):
        _favorable(now=EVENING.replace(tzinfo=None))
    with pytest.raises(ValueError, match="unit"):
        _favorable(unit="K")
    with pytest.raises(ValueError, match="anyone_home"):
        _favorable(anyone_home=1)
    with pytest.raises(ValueError, match="aqi_good"):
        _favorable(aqi_good="good")
    with pytest.raises(ValueError, match="forecast"):
        _favorable(forecast=[(EVENING, 74.0)])
    with pytest.raises(ValueError, match="forecast"):
        _favorable(forecast=[_point(EVENING.replace(tzinfo=None), 74.0)])
    with pytest.raises(ValueError, match="zone"):
        _favorable(zones=[_zone(regime="fan")])
    with pytest.raises(ValueError, match="t_in"):
        _favorable(zones=[_zone(t_in=float("nan"))])
    with pytest.raises(ValueError, match="rh_in"):
        _favorable(zones=[_zone(rh_in="50")])
    with pytest.raises(ValueError, match="min_temp"):
        _favorable(zones=[_zone(limits=ComfortLimits(None, 78.0, 55.0))])
    with pytest.raises(ValueError, match="zones"):
        _favorable(zones=["zone_a"])
    with pytest.raises(ValueError, match="ComfortSettings"):
        _favorable(s=None)
    with pytest.raises(ValueError, match="quiet_start"):
        _favorable(s=dataclasses.replace(S, quiet_start="22:00"))
    assert _favorable(anyone_home=np.True_) == (True, REASON_COOL)


def test_error_messages_have_no_reprs():
    with pytest.raises(ValueError) as info:
        _favorable(zones=[_zone(regime="fan")])
    assert "'" not in str(info.value)


# --- close_reason ---------------------------------------------------------------

OPEN_NOW = EVENING.replace(hour=19)
OPEN_ZONE = _zone(t_in=75.0, rh_in=50.0)
OPEN_FORECAST = _forecast(OPEN_NOW, [72.0, 72.0, 72.0], step=30 * MIN)


def _close(now=OPEN_NOW, forecast=OPEN_FORECAST, zones=None, s=S, unit=UNIT_F):
    zones = [OPEN_ZONE] if zones is None else zones
    return close_reason(now, forecast, zones, s, unit)


def test_no_close_reason_when_all_is_well():
    assert _close() is None


def test_close_ignores_quiet_hours_regime_and_later_rain():
    now = OPEN_NOW.replace(hour=23)
    forecast = _forecast(now, [72.0, 72.0, 72.0, 72.0, 72.0], step=30 * MIN)
    forecast[2] = dataclasses.replace(forecast[2], precip_probability=90.0)  # +60 min
    zones = [_zone(t_in=75.0, regime="idle"), _zone(t_in=75.0, regime="heat")]
    assert _close(now=now, forecast=forecast, zones=zones) is None


@pytest.mark.parametrize(
    ("offset", "closes"),
    [(0, True), (29, True), (30, True), (31, False)],
)
def test_rain_within_30_minutes(offset, closes):
    forecast = [_point(OPEN_NOW, 72.0), _point(OPEN_NOW + offset * MIN, 72.0, pop=50.0)]
    if offset == 0:
        forecast = forecast[1:]
    assert _close(forecast=forecast) == (CLOSE_RAIN if closes else None)


def test_rain_amount_closes():
    forecast = [_point(OPEN_NOW - 10 * MIN, 72.0, pop=None, precip=0.5)]
    assert _close(forecast=forecast) == CLOSE_RAIN


@pytest.mark.parametrize(
    ("t_in", "outdoor", "closes"),
    [
        # Near the max: closes only while outdoor air is warmer than inside.
        (77.0, 77.5, True),
        (77.0, 77.0, False),  # level: moves the zone neither way
        (77.0, 76.0, False),
        (79.0, 80.0, True),
        (79.0, 76.0, False),  # past the max but being cooled
        (76.9, 76.95, False),  # not within 1 degree
        # Near the min: closes only while outdoor air is cooler than inside.
        (71.0, 70.5, True),
        (71.0, 71.0, False),
        (71.0, 72.0, False),
        (68.5, 72.0, False),  # past the min but being warmed
        (68.5, 60.0, True),
        (71.1, 71.05, False),
    ],
)
def test_close_near_a_limit_only_when_outdoor_air_pushes_toward_it(t_in, outdoor, closes):
    zone = _zone(t_in=t_in, rh_in=50.0)
    result = _close(forecast=[_point(OPEN_NOW, outdoor)], zones=[zone])
    if closes:
        assert result == CLOSE_NEAR_LIMIT
    else:
        assert result != CLOSE_NEAR_LIMIT


def test_brief_favorable_case_does_not_close_right_away():
    # t_in 77 against a max of 78, cooling with 74-72 F air: favorable, and
    # the near-max zone is being cooled, so there is no reason to close.
    assert _favorable() == (True, REASON_COOL)
    assert _close(now=EVENING, forecast=COOL_EVENING, zones=[_zone()]) is None
    heating = _zone(t_in=68.5, regime="heat")
    warm = _forecast(EVENING, [74.0, 73.0, 72.0])
    assert _favorable(forecast=warm, zones=[heating]) == (True, REASON_WARM)
    assert _close(now=EVENING, forecast=warm, zones=[heating]) is None


def test_near_limit_closes_when_outdoor_is_unknown():
    zone = _zone(t_in=77.5, rh_in=50.0)
    assert _close(forecast=[], zones=[zone]) == CLOSE_NEAR_LIMIT
    nan_now = [_point(OPEN_NOW, float("nan"))]
    assert _close(forecast=nan_now, zones=[zone]) == CLOSE_NEAR_LIMIT


def _dew_for(t_in, rh):
    return psychro_dew_point(t_in, rh, UNIT_F)


def test_indoor_humidity_closes_only_when_outdoor_air_is_not_drier():
    # rh_in 62 against a goal of 55 with dry outdoor air: stays open.
    dry = [_point(OPEN_NOW, 72.0, dew=50.0)]
    assert _close(forecast=dry, zones=[_zone(t_in=75.0, rh_in=62.0)]) is None
    # Outdoor air exactly as humid (at t_in) as inside: closes.
    dew = 70.0
    level = rh_at(75.0, dew, UNIT_F)
    assert level > 60.0
    humid = [_point(OPEN_NOW, 72.0, dew=dew)]
    assert _close(forecast=humid, zones=[_zone(t_in=75.0, rh_in=level)]) == (
        CLOSE_INDOOR_HUMID
    )
    # Slightly drier outdoors: the indoor rule does not close (outdoor air
    # is still above the goal, so the later rule does).
    zone = _zone(t_in=75.0, rh_in=level + 0.01)
    assert _close(forecast=humid, zones=[zone]) == CLOSE_TOO_HUMID


@pytest.mark.parametrize(("rh_in", "closes"), [(60.0, False), (60.1, True), (None, False)])
def test_close_when_indoor_humidity_above_goal_plus_5(rh_in, closes):
    # Outdoor air at 61 % RH at t_in: never drier than rh_in here.
    forecast = [_point(OPEN_NOW, 72.0, dew=_dew_for(75.0, 61.0))]
    zone = _zone(t_in=75.0, rh_in=rh_in)
    assert _close(forecast=forecast, zones=[zone]) == (
        CLOSE_INDOOR_HUMID if closes else CLOSE_TOO_HUMID
    )


def test_indoor_humidity_closes_when_outdoor_humidity_is_unknown():
    zone = _zone(t_in=75.0, rh_in=70.0)
    assert _close(forecast=[], zones=[zone]) == CLOSE_INDOOR_HUMID
    unknown = [_point(OPEN_NOW, 72.0, dew=None, humidity=None)]
    assert _close(forecast=unknown, zones=[zone]) == CLOSE_INDOOR_HUMID
    out_of_range = [_point(OPEN_NOW, 72.0, dew=-200.0)]
    assert _close(forecast=out_of_range, zones=[zone]) == CLOSE_INDOOR_HUMID


@pytest.mark.parametrize(
    ("temp", "closes"), [(70.9, True), (71.0, False), (77.0, False), (77.1, True)]
)
def test_close_when_outdoor_leaves_the_band(temp, closes):
    forecast = [_point(OPEN_NOW, temp)]
    assert _close(forecast=forecast) == (CLOSE_NO_HELP if closes else None)


def test_close_uses_only_the_covering_point_for_outdoor_checks():
    forecast = [
        _point(OPEN_NOW - 10 * MIN, 72.0),
        _point(OPEN_NOW + 10 * MIN, 60.0, dew=70.0),
    ]
    assert _close(forecast=forecast) is None


def test_close_when_outdoor_too_humid():
    forecast = [_point(OPEN_NOW, 72.0, dew=70.0)]
    assert _close(forecast=forecast) == CLOSE_TOO_HUMID
    # A dew point outside the formula's range is unknown, not humid.
    forecast = [_point(OPEN_NOW, 72.0, dew=-200.0)]
    assert _close(forecast=forecast) == CLOSE_HUMIDITY_UNKNOWN


def test_close_when_outdoor_humidity_unknown():
    forecast = [_point(OPEN_NOW, 72.0, dew=None, humidity=None)]
    assert _close(forecast=forecast) == CLOSE_HUMIDITY_UNKNOWN
    forecast = [_point(OPEN_NOW, 72.0, dew=None, humidity=40.0)]
    assert _close(forecast=forecast) is None


def test_close_without_forecast():
    assert _close(forecast=[]) == CLOSE_NO_FORECAST
    future_only = [_point(OPEN_NOW + 45 * MIN, 72.0)]
    assert _close(forecast=future_only) == CLOSE_NO_FORECAST
    nan_now = [_point(OPEN_NOW, float("nan"))]
    assert _close(forecast=nan_now) == CLOSE_NO_FORECAST


@pytest.mark.parametrize(("age", "fresh"), [(89, True), (90, True), (91, False)])
def test_close_when_the_covering_point_is_stale(age, fresh):
    forecast = [_point(OPEN_NOW - age * MIN, 72.0)]
    assert _close(forecast=forecast) == (None if fresh else CLOSE_NO_FORECAST)


def test_rain_closes_even_without_a_covering_point():
    future_rain = [_point(OPEN_NOW + 20 * MIN, 72.0, pop=60.0)]
    assert _close(forecast=future_rain) == CLOSE_RAIN


def test_close_reason_order():
    near_and_humid = _zone(t_in=77.5, rh_in=70.0)
    humid_inside = _zone(t_in=75.0, rh_in=70.0)
    wet_hot_humid = [_point(OPEN_NOW, 80.0, dew=70.0, pop=90.0)]
    hot_humid = [_point(OPEN_NOW, 80.0, dew=70.0)]
    humid_cold = [_point(OPEN_NOW, 60.0, dew=58.0)]
    humid = [_point(OPEN_NOW, 72.0, dew=70.0)]
    assert _close(forecast=wet_hot_humid, zones=[near_and_humid]) == CLOSE_RAIN
    assert _close(forecast=hot_humid, zones=[near_and_humid]) == CLOSE_NEAR_LIMIT
    assert _close(forecast=[], zones=[near_and_humid]) == CLOSE_NEAR_LIMIT
    assert _close(forecast=humid, zones=[humid_inside]) == CLOSE_INDOOR_HUMID
    assert _close(forecast=[], zones=[humid_inside]) == CLOSE_INDOOR_HUMID
    assert _close(forecast=[], zones=[OPEN_ZONE]) == CLOSE_NO_FORECAST
    assert _close(forecast=humid_cold) == CLOSE_NO_HELP
    assert _close(forecast=humid) == CLOSE_TOO_HUMID


def test_close_checks_every_zone():
    zones = [OPEN_ZONE, _zone(t_in=77.0, zone_id="zone_b")]
    assert _close(forecast=[_point(OPEN_NOW, 77.5)], zones=zones) == CLOSE_NEAR_LIMIT


def test_close_without_zones_is_none():
    wet = [_point(OPEN_NOW, 90.0, dew=None, pop=90.0)]
    assert _close(forecast=wet, zones=[]) is None
    assert _close(forecast=[], zones=[]) is None


def test_open_favorable_implies_no_close_reason_sweep():
    """Seeded sweep: whenever opening is advised, closing is not."""
    rng = random.Random(20261203)
    grid = [x / 2 for x in range(120, 171)]  # 60.0 .. 85.0 in 0.5 steps
    favorable_count = 0
    for _ in range(20000):
        limits = ComfortLimits(
            rng.choice([67.0, 68.0, 70.0]),
            rng.choice([76.0, 78.0, 80.0]),
            rng.choice([50.0, 55.0, 60.0]),
        )
        zones = [
            _zone(
                t_in=rng.choice([x for x in grid if 64.0 <= x <= 84.0]),
                rh_in=rng.choice([None, 40.0, 55.0, 60.0, 62.0, 65.0, 70.0]),
                regime=rng.choice(["cool", "heat", "idle"]),
                limits=limits,
                zone_id=f"zone_{i}",
            )
            for i in range(rng.randint(1, 3))
        ]
        temps = [rng.choice(grid) for _ in range(3)]
        dew = rng.choice([None, 40.0, 45.0, 50.0, 55.0, 60.0, 65.0])
        humidity = rng.choice([None, 30.0, 50.0])
        forecast = [
            _point(EVENING + i * HOUR - 10 * MIN, t, dew=dew, humidity=humidity)
            for i, t in enumerate(temps)
        ]
        ok, _ = open_favorable(EVENING, forecast, zones, S, UNIT_F, True, True)
        if ok:
            favorable_count += 1
            assert close_reason(EVENING, forecast, zones, S, UNIT_F) is None, (
                zones,
                forecast,
            )
    assert favorable_count > 150  # 181 with this seed


def test_level_outdoor_air_at_max_minus_1_neither_opens_wrongly_nor_closes():
    # zone_a sits at max - 1 with outdoor air at the same temperature (inside
    # the open band); zone_b is cooled, so opening is advised.
    zones = [_zone(t_in=77.0, regime="idle"), _zone(t_in=79.0, zone_id="zone_b")]
    forecast = [_point(EVENING, 77.0)]
    assert _favorable(forecast=forecast, zones=zones) == (True, REASON_COOL)
    assert _close(now=EVENING, forecast=forecast, zones=zones) is None


def test_close_in_celsius():
    limits = ComfortLimits(21.0, 26.0, 55.0)
    forecast = [_point(OPEN_NOW, 23.0, dew=10.0)]
    assert _close(forecast=forecast, zones=[_zone(t_in=23.0, limits=limits)], unit=UNIT_C) is None
    near = [_point(OPEN_NOW, 25.45, dew=10.0)]
    assert (
        _close(forecast=near, zones=[_zone(t_in=25.4, limits=limits)], unit=UNIT_C)
        == CLOSE_NEAR_LIMIT
    )
    not_near = [_point(OPEN_NOW, 25.35, dew=10.0)]
    assert (
        _close(forecast=not_near, zones=[_zone(t_in=25.3, limits=limits)], unit=UNIT_C)
        is None
    )


def test_close_reason_validation():
    with pytest.raises(ValueError, match="now"):
        _close(now=OPEN_NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="unit"):
        _close(unit="F")
    with pytest.raises(ValueError, match="t_in"):
        _close(zones=[_zone(t_in=None)])
    with pytest.raises(ValueError, match="ComfortSettings"):
        _close(s={})
    with pytest.raises(ValueError, match="forecast"):
        _close(forecast="rain")
    with pytest.raises(ValueError, match="zones"):
        _close(zones=5)


# --- WindowMachine --------------------------------------------------------------

T0 = datetime(2026, 10, 15, 18, 0, tzinfo=NY)


def _tick(m, now, favorable=False, reason=None, sensors_mode=False, sensors_open=None, **kw):
    return m.tick(now, favorable, reason, sensors_mode, sensors_open, **kw)


def _opened(at=T0):
    m = WindowMachine()
    assert m.on_user("OPENED", at) == [PAUSE_HVAC]
    return m


def test_fresh_machine():
    m = WindowMachine()
    assert m.state == "closed"
    assert m.snooze_until is None
    assert m.notified_this_spell is False
    assert m.close_reminders_sent == 0
    assert m.last_close_notice is None
    assert m.forgotten_reminded is False
    assert m.prev_modes == {}
    assert m.opened_at is None


def test_open_notice_sent_once_per_spell():
    m = WindowMachine()
    assert _tick(m, T0, favorable=True) == [NOTIFY_OPEN]
    assert m.notified_this_spell is True
    assert _tick(m, T0 + 15 * MIN, favorable=True) == []
    assert _tick(m, T0 + 30 * MIN, favorable=False) == []
    assert m.notified_this_spell is False
    assert _tick(m, T0 + 45 * MIN, favorable=True) == [NOTIFY_OPEN]


def test_no_open_notice_while_open():
    m = _opened()
    assert _tick(m, T0 + MIN, favorable=True) == []


def test_a_spell_with_the_windows_open_counts_as_notified():
    # Opened while unfavorable; the spell starts while open.
    m = WindowMachine()
    assert _tick(m, T0) == []
    assert m.on_user("OPENED", T0 + MIN) == [PAUSE_HVAC]
    assert _tick(m, T0 + 2 * MIN) == []
    assert m.notified_this_spell is False
    assert _tick(m, T0 + 3 * MIN, favorable=True) == []
    assert m.notified_this_spell is True
    # Closing during the spell sends no "good time to open" right away...
    assert m.on_user("CLOSED", T0 + HOUR) == [RESUME_HVAC]
    assert _tick(m, T0 + HOUR + MIN, favorable=True) == []
    # ...but the next spell does.
    assert _tick(m, T0 + 2 * HOUR) == []
    assert _tick(m, T0 + 3 * HOUR, favorable=True) == [NOTIFY_OPEN]


def test_sensors_closing_during_a_spell_sends_no_open_notice():
    m = WindowMachine()
    kw = dict(sensors_mode=True, favorable=True)
    assert _tick(m, T0, sensors_open=True, **kw) == [PAUSE_HVAC]
    assert _tick(m, T0 + HOUR, sensors_open=False, **kw) == [RESUME_HVAC]
    assert _tick(m, T0 + HOUR + MIN, sensors_open=False, **kw) == []


def test_closing_does_not_restart_the_spell():
    m = WindowMachine()
    assert _tick(m, T0, favorable=True) == [NOTIFY_OPEN]
    assert m.on_user("OPENED", T0 + MIN) == [PAUSE_HVAC]
    assert m.on_user("CLOSED", T0 + HOUR) == [RESUME_HVAC]
    assert _tick(m, T0 + HOUR + MIN, favorable=True) == []


def test_not_now_snoozes_for_3_hours():
    m = WindowMachine()
    assert _tick(m, T0, favorable=True) == [NOTIFY_OPEN]
    assert m.on_user("NOT_NOW", T0 + MIN) == []
    assert m.snooze_until == (T0 + MIN + 3 * HOUR).astimezone(UTC)
    assert _tick(m, T0 + 10 * MIN, favorable=False) == []
    # A new spell within the snooze gets no notice...
    assert _tick(m, T0 + 20 * MIN, favorable=True) == []
    assert _tick(m, T0 + 3 * HOUR, favorable=True) == []
    # ...but the same spell does once the snooze ends, as it was never notified.
    assert _tick(m, T0 + MIN + 3 * HOUR, favorable=True) == [NOTIFY_OPEN]
    assert m.snooze_until is None


def test_not_now_without_a_notice_still_snoozes():
    m = WindowMachine()
    assert m.on_user("NOT_NOW", T0) == []
    assert _tick(m, T0 + HOUR, favorable=True) == []
    assert _tick(m, T0 + 3 * HOUR, favorable=True) == [NOTIFY_OPEN]


def test_snooze_spans_spring_forward_in_real_time():
    # 2026-03-08 00:30 EST (05:30 UTC) + 3 h = 08:30 UTC = 04:30 EDT.
    start = datetime(2026, 3, 8, 0, 30, tzinfo=NY)
    m = WindowMachine()
    assert m.on_user("NOT_NOW", start) == []
    assert m.snooze_until == datetime(2026, 3, 8, 8, 30, tzinfo=UTC)
    # 03:30 EDT is 3 wall-clock hours later but only 2 real hours.
    assert _tick(m, datetime(2026, 3, 8, 3, 30, tzinfo=NY), favorable=True) == []
    assert _tick(m, datetime(2026, 3, 8, 4, 29, tzinfo=NY), favorable=True) == []
    assert _tick(m, datetime(2026, 3, 8, 4, 30, tzinfo=NY), favorable=True) == [
        NOTIFY_OPEN
    ]


def test_snooze_spans_fall_back_in_real_time():
    # 2026-11-01 00:30 EDT (04:30 UTC) + 3 h = 07:30 UTC = 02:30 EST.
    start = datetime(2026, 11, 1, 0, 30, tzinfo=NY)
    m = WindowMachine()
    m.on_user("NOT_NOW", start)
    assert _tick(m, datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=NY), favorable=True) == []
    assert _tick(m, datetime(2026, 11, 1, 2, 29, tzinfo=NY), favorable=True) == []
    assert _tick(m, datetime(2026, 11, 1, 2, 30, tzinfo=NY), favorable=True) == [
        NOTIFY_OPEN
    ]


def test_opened_pauses_and_ignores_repeats():
    m = _opened()
    assert m.state == "open"
    assert m.opened_at == T0.astimezone(UTC)
    assert m.on_user("OPENED", T0 + MIN) == []
    assert m.opened_at == T0.astimezone(UTC)


def test_closed_resumes_and_ignores_repeats():
    m = WindowMachine()
    assert m.on_user("CLOSED", T0) == []
    m = _opened()
    assert m.on_user("CLOSED", T0 + HOUR) == [RESUME_HVAC]
    assert m.state == "closed"
    assert m.on_user("CLOSED", T0 + HOUR) == []


def test_close_reminders_0_1_2_then_silence():
    m = _opened()
    r = CLOSE_RAIN
    assert _tick(m, T0 + MIN, reason=r) == [("notify_close", 0)]
    assert _tick(m, T0 + 30 * MIN, reason=r) == []
    assert _tick(m, T0 + 31 * MIN, reason=r) == [("notify_close", 1)]
    assert _tick(m, T0 + 60 * MIN, reason=r) == []
    assert _tick(m, T0 + 61 * MIN, reason=r) == [("notify_close", 2)]
    for minutes in (91, 121, 180, 240):
        assert _tick(m, T0 + minutes * MIN, reason=r) == []
    assert m.close_reminders_sent == 3
    assert m.on_user("CLOSED", T0 + 4 * HOUR) == [RESUME_HVAC]
    assert m.close_reminders_sent == 0
    assert m.last_close_notice is None
    assert m.on_user("OPENED", T0 + 4 * HOUR + MIN) == [PAUSE_HVAC]
    assert _tick(m, T0 + 4 * HOUR + MIN, reason=r) == [("notify_close", 0)]


def test_no_close_reminder_without_reason_or_while_closed():
    m = WindowMachine()
    assert _tick(m, T0, reason=CLOSE_RAIN) == []
    m = _opened()
    assert _tick(m, T0 + MIN) == []
    assert _tick(m, T0 + HOUR) == []


def test_close_counter_and_spacing_continue_when_the_reason_returns():
    m = _opened()
    assert _tick(m, T0, reason=CLOSE_RAIN) == [("notify_close", 0)]
    assert _tick(m, T0 + 10 * MIN) == []
    # Back after 20 minutes: still within the spacing of the first notice.
    assert _tick(m, T0 + 20 * MIN, reason=CLOSE_NO_HELP) == []
    assert _tick(m, T0 + 30 * MIN, reason=CLOSE_NO_HELP) == [("notify_close", 1)]
    assert _tick(m, T0 + 2 * HOUR) == []
    assert _tick(m, T0 + 3 * HOUR, reason=CLOSE_RAIN) == [("notify_close", 2)]


def test_close_spacing_across_fall_back_is_real_time():
    # 01:50 EDT is 05:50 UTC; 01:10 EST (second pass) is 06:10 UTC.
    first = datetime(2026, 11, 1, 1, 50, tzinfo=NY)
    m = _opened(first - HOUR)
    assert _tick(m, first, reason=CLOSE_RAIN) == [("notify_close", 0)]
    assert _tick(m, datetime(2026, 11, 1, 1, 10, fold=1, tzinfo=NY), reason=CLOSE_RAIN) == []
    assert _tick(m, datetime(2026, 11, 1, 1, 20, fold=1, tzinfo=NY), reason=CLOSE_RAIN) == [
        ("notify_close", 1)
    ]


def test_forgotten_reminder_at_2300_and_auto_close_at_2330():
    m = _opened(T0.replace(hour=21))
    assert _tick(m, T0.replace(hour=22, minute=59)) == []
    assert _tick(m, T0.replace(hour=23)) == [NOTIFY_FORGOTTEN]
    assert m.forgotten_reminded is True
    assert _tick(m, T0.replace(hour=23, minute=10)) == []
    assert _tick(m, T0.replace(hour=23, minute=29)) == []
    assert _tick(m, T0.replace(hour=23, minute=30)) == [RESUME_HVAC]
    assert m.state == "closed"
    assert m.forgotten_reminded is False
    assert m.opened_at is None
    assert m.close_reminders_sent == 0
    assert _tick(m, T0.replace(hour=23, minute=31)) == []


def test_forgotten_reminder_with_a_close_reason():
    m = _opened(T0.replace(hour=21))
    assert _tick(m, T0.replace(hour=23), reason=CLOSE_NO_HELP) == [
        NOTIFY_FORGOTTEN,
        ("notify_close", 0),
    ]


def test_auto_close_without_the_reminder_tick():
    m = _opened(T0.replace(hour=21))
    assert _tick(m, T0.replace(hour=23, minute=45)) == [RESUME_HVAC]


@pytest.mark.parametrize("hours", [8, 12, 13, 16, 20])  # 02:00 .. 14:00 next day
def test_auto_close_at_the_first_tick_after_2330(hours):
    m = _opened(T0.replace(hour=20))
    assert _tick(m, T0 + timedelta(hours=hours)) == [RESUME_HVAC]
    assert m.state == "closed"


def test_ha_down_from_2200_to_0730():
    m = _opened(T0.replace(hour=22))
    assert _tick(m, T0 + timedelta(hours=13, minutes=30)) == [RESUME_HVAC]


def test_auto_close_does_not_depend_on_quiet_end():
    assert "quiet_end" not in inspect.signature(WindowMachine.tick).parameters
    # The old probes: 23:15 reminds, 23:30 closes, whatever the quiet hours.
    m = _opened(T0.replace(hour=20))
    assert _tick(m, T0.replace(hour=23, minute=15)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, T0.replace(hour=23, minute=30)) == [RESUME_HVAC]


def test_spell_opened_after_2300_does_not_qualify():
    m = _opened(T0.replace(hour=23, minute=10))
    assert _tick(m, T0.replace(hour=23, minute=15)) == []
    assert _tick(m, T0.replace(hour=23, minute=30)) == []
    assert _tick(m, T0 + timedelta(hours=8)) == []  # 02:00
    assert _tick(m, T0 + timedelta(hours=13, minutes=30)) == []  # 07:30
    assert _tick(m, T0 + timedelta(hours=28, minutes=59)) == []  # 22:59
    assert m.state == "open"
    # It does qualify the next night.
    next_day = T0 + timedelta(days=1)
    assert _tick(m, next_day.replace(hour=23)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, next_day.replace(hour=23, minute=30)) == [RESUME_HVAC]


def test_spell_opened_exactly_at_2300_does_not_qualify():
    m = _opened(T0.replace(hour=23))
    assert _tick(m, T0.replace(hour=23, minute=5)) == []
    assert _tick(m, T0.replace(hour=23, minute=40)) == []


def test_forgotten_tap_on_spring_forward_night():
    # Opened 2026-03-07 22:30 EST; the clocks jump 02:00 -> 03:00 on 03-08.
    m = _opened(datetime(2026, 3, 7, 22, 30, tzinfo=NY))
    assert _tick(m, datetime(2026, 3, 7, 23, 0, tzinfo=NY)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, datetime(2026, 3, 8, 3, 30, tzinfo=NY)) == [RESUME_HVAC]
    # Opened after the jump (after the most recent 23:00): no auto-close.
    m = _opened(datetime(2026, 3, 8, 3, 15, tzinfo=NY))
    assert _tick(m, datetime(2026, 3, 8, 3, 45, tzinfo=NY)) == []
    # The 23:00 of the 23-hour day itself.
    assert _tick(m, datetime(2026, 3, 8, 23, 0, tzinfo=NY)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, datetime(2026, 3, 8, 23, 30, tzinfo=NY)) == [RESUME_HVAC]


def test_forgotten_tap_on_fall_back_night():
    # Opened 2026-10-31 23:15 EDT, after that night's 23:00: never qualifies,
    # not even in the repeated hour.
    m = _opened(datetime(2026, 10, 31, 23, 15, tzinfo=NY))
    assert _tick(m, datetime(2026, 11, 1, 1, 30, tzinfo=NY)) == []
    assert _tick(m, datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=NY)) == []
    # Opened 22:45 EDT: auto-closed in the repeated hour.
    m = _opened(datetime(2026, 10, 31, 22, 45, tzinfo=NY))
    assert _tick(m, datetime(2026, 11, 1, 1, 30, fold=1, tzinfo=NY)) == [RESUME_HVAC]
    # The 25-hour day's own 23:00.
    m = _opened(datetime(2026, 11, 1, 0, 30, tzinfo=NY))
    assert _tick(m, datetime(2026, 11, 1, 22, 59, tzinfo=NY)) == []
    assert _tick(m, datetime(2026, 11, 1, 23, 0, tzinfo=NY)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, datetime(2026, 11, 1, 23, 30, tzinfo=NY)) == [RESUME_HVAC]


def test_no_forgotten_tap_logic_in_sensor_mode():
    m = WindowMachine()
    assert _tick(m, T0.replace(hour=21), sensors_mode=True, sensors_open=True) == [
        PAUSE_HVAC
    ]
    assert _tick(m, T0.replace(hour=23), sensors_mode=True, sensors_open=True) == []
    assert _tick(m, T0.replace(hour=23, minute=30), sensors_mode=True, sensors_open=True) == []
    assert m.state == "open"


def test_sensor_mode_follows_the_sensors():
    m = WindowMachine()
    kw = dict(sensors_mode=True)
    assert _tick(m, T0, sensors_open=False, **kw) == []
    assert _tick(m, T0 + MIN, sensors_open=True, **kw) == [PAUSE_HVAC]
    assert m.state == "open"
    assert m.opened_at == (T0 + MIN).astimezone(UTC)
    assert _tick(m, T0 + 2 * MIN, sensors_open=True, **kw) == []
    assert _tick(m, T0 + 3 * MIN, sensors_open=None, **kw) == []
    assert m.state == "open"
    assert _tick(m, T0 + 4 * MIN, sensors_open=False, **kw) == [RESUME_HVAC]
    assert m.state == "closed"
    assert _tick(m, T0 + 5 * MIN, sensors_open=None, **kw) == []
    assert m.state == "closed"


def test_sensor_mode_ignores_opened_and_closed_taps():
    m = WindowMachine()
    assert m.on_user("OPENED", T0, sensors_mode=True) == []
    assert m.state == "closed"
    _tick(m, T0, sensors_mode=True, sensors_open=True)
    assert m.on_user("CLOSED", T0 + MIN, sensors_mode=True) == []
    assert m.state == "open"
    assert m.on_user("NOT_NOW", T0 + MIN, sensors_mode=True) == []
    assert m.snooze_until == (T0 + MIN + 3 * HOUR).astimezone(UTC)


def test_sensor_mode_still_sends_notices():
    m = WindowMachine()
    kw = dict(sensors_mode=True)
    assert _tick(m, T0, favorable=True, sensors_open=False, **kw) == [NOTIFY_OPEN]
    assert _tick(m, T0 + MIN, sensors_open=True, reason=CLOSE_RAIN, **kw) == [
        PAUSE_HVAC,
        ("notify_close", 0),
    ]
    assert _tick(m, T0 + 31 * MIN, sensors_open=True, reason=CLOSE_RAIN, **kw) == [
        ("notify_close", 1)
    ]
    assert _tick(m, T0 + 40 * MIN, sensors_open=False, **kw) == [RESUME_HVAC]
    assert m.close_reminders_sent == 0


def test_sensors_close_a_button_opened_state():
    m = _opened()
    assert _tick(m, T0 + MIN, sensors_mode=True, sensors_open=False) == [RESUME_HVAC]


def test_forgotten_tap_after_ha_down_across_dst_nights():
    # Spring forward: opened 03-07 22:30 EST, first tick 03-08 09:00 EDT.
    m = _opened(datetime(2026, 3, 7, 22, 30, tzinfo=NY))
    assert _tick(m, datetime(2026, 3, 8, 9, 0, tzinfo=NY)) == [RESUME_HVAC]
    # Fall back: opened 10-31 22:45 EDT, first tick 11-01 08:00 EST.
    m = _opened(datetime(2026, 10, 31, 22, 45, tzinfo=NY))
    assert _tick(m, datetime(2026, 11, 1, 8, 0, tzinfo=NY)) == [RESUME_HVAC]
    # Opened between 23:00 and 23:30 on the fall-back eve: not that night.
    m = _opened(datetime(2026, 10, 31, 23, 10, tzinfo=NY))
    assert _tick(m, datetime(2026, 11, 1, 8, 0, tzinfo=NY)) == []
    assert _tick(m, datetime(2026, 11, 1, 23, 0, tzinfo=NY)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, datetime(2026, 11, 1, 23, 30, tzinfo=NY)) == [RESUME_HVAC]


def test_sensor_mode_with_unknown_sensors_falls_back_to_the_forgotten_tap():
    m = WindowMachine()
    kw = dict(sensors_mode=True)
    assert _tick(m, T0.replace(hour=21), sensors_open=True, **kw) == [PAUSE_HVAC]
    assert _tick(m, T0.replace(hour=23), sensors_open=None, **kw) == [NOTIFY_FORGOTTEN]
    assert _tick(m, T0.replace(hour=23, minute=10), sensors_open=None, **kw) == []
    assert _tick(m, T0.replace(hour=23, minute=30), sensors_open=None, **kw) == [
        RESUME_HVAC
    ]
    assert m.state == "closed"
    # The sensors come back open: a new spell.
    assert _tick(m, T0.replace(hour=23, minute=40), sensors_open=True, **kw) == [
        PAUSE_HVAC
    ]


def test_sensor_mode_with_known_sensors_has_no_forgotten_tap():
    m = WindowMachine()
    kw = dict(sensors_mode=True, sensors_open=True)
    assert _tick(m, T0.replace(hour=21), **kw) == [PAUSE_HVAC]
    assert _tick(m, T0.replace(hour=23), **kw) == []
    assert _tick(m, T0.replace(hour=23, minute=30), **kw) == []
    assert _tick(m, T0 + timedelta(hours=13, minutes=30), **kw) == []


def test_switching_to_button_mode_while_open_applies_the_forgotten_tap():
    m = WindowMachine()
    assert _tick(m, T0.replace(hour=21), sensors_mode=True, sensors_open=True) == [
        PAUSE_HVAC
    ]
    assert _tick(m, T0.replace(hour=23)) == [NOTIFY_FORGOTTEN]
    assert _tick(m, T0.replace(hour=23, minute=30)) == [RESUME_HVAC]


def test_forgotten_reminder_once_a_night_while_the_spell_continues():
    # Sensors known open (no tap logic) in between, unknown at 23:00.
    m = WindowMachine()
    assert _tick(m, T0.replace(hour=21), sensors_mode=True, sensors_open=True) == [
        PAUSE_HVAC
    ]
    assert _tick(m, T0.replace(hour=23), sensors_mode=True) == [NOTIFY_FORGOTTEN]
    assert _tick(m, T0.replace(hour=23, minute=5), sensors_mode=True) == []
    assert m.forgotten_reminded is True
    assert _tick(m, T0.replace(hour=23, minute=20), sensors_mode=True, sensors_open=True) == []
    assert _tick(m, T0.replace(hour=23, minute=40), sensors_mode=True, sensors_open=True) == []
    assert m.state == "open"


def test_snooze_ending_inside_a_notified_spell_sends_nothing():
    m = WindowMachine()
    assert _tick(m, T0, favorable=True) == [NOTIFY_OPEN]
    assert m.on_user("NOT_NOW", T0 + MIN) == []
    for minutes in (30, 120, 181, 182, 240):
        assert _tick(m, T0 + minutes * MIN, favorable=True) == []
    assert m.snooze_until is None


def test_round_trip_mid_open():
    m = WindowMachine()
    assert _tick(m, T0, favorable=True) == [NOTIFY_OPEN]
    assert m.on_user("OPENED", T0 + MIN) == [PAUSE_HVAC]
    m.prev_modes = {"zone_a": "cool", "zone_b": "heat_cool"}
    assert _tick(m, T0 + 2 * MIN, favorable=True, reason=CLOSE_NO_HELP) == [
        ("notify_close", 0)
    ]
    m.on_user("NOT_NOW", T0 + 3 * MIN)
    data = json.loads(json.dumps(m.to_dict()))
    restored = WindowMachine.from_dict(data)
    for field in (
        "state",
        "snooze_until",
        "notified_this_spell",
        "close_reminders_sent",
        "last_close_notice",
        "forgotten_reminded",
        "prev_modes",
        "opened_at",
    ):
        assert getattr(restored, field) == getattr(m, field), field
    assert restored.state == "open"
    assert restored.prev_modes == {"zone_a": "cool", "zone_b": "heat_cool"}
    # After the restart: nothing resumes, and the reminders keep their spacing.
    assert _tick(restored, T0 + 10 * MIN, favorable=True, reason=CLOSE_NO_HELP) == []
    assert _tick(restored, T0 + 32 * MIN, favorable=True, reason=CLOSE_NO_HELP) == [
        ("notify_close", 1)
    ]


def test_round_trip_keeps_the_forgotten_reminder():
    m = _opened(T0.replace(hour=21))
    assert _tick(m, T0.replace(hour=23)) == [NOTIFY_FORGOTTEN]
    restored = WindowMachine.from_dict(m.to_dict())
    assert _tick(restored, T0.replace(hour=23, minute=10)) == []
    assert _tick(restored, T0.replace(hour=23, minute=30)) == [RESUME_HVAC]


def test_to_dict_is_json_safe_with_utc_iso_times():
    m = _opened()
    m.on_user("NOT_NOW", T0)
    data = m.to_dict()
    assert data == {
        "state": "open",
        "snooze_until": "2026-10-16T01:00:00+00:00",
        "notified_this_spell": True,
        "close_reminders_sent": 0,
        "last_close_notice": None,
        "forgotten_reminded": False,
        "prev_modes": {},
        "opened_at": T0.astimezone(UTC).isoformat(),
    }
    assert data["opened_at"].endswith("+00:00")
    json.dumps(data)
    # A copy: changing it does not change the machine.
    data["prev_modes"]["zone_a"] = "cool"
    assert m.prev_modes == {}


def _good_dict():
    m = _opened()
    m.prev_modes = {"zone_a": "cool"}
    _tick(m, T0 + MIN, reason=CLOSE_RAIN)
    return m.to_dict()


@pytest.mark.parametrize(
    "change",
    [
        {"state": "ajar"},
        {"state": None},
        {"snooze_until": "tomorrow"},
        {"snooze_until": "2026-10-15T18:00:00"},  # naive
        {"snooze_until": 12345},
        {"last_close_notice": "2026-13-01T00:00:00+00:00"},
        {"last_close_notice": "0001-01-01T00:00:00+14:00"},  # not expressible in UTC
        {"opened_at": None},  # open without a start
        {"notified_this_spell": 1},
        {"forgotten_reminded": "no"},
        {"close_reminders_sent": -1},
        {"close_reminders_sent": 4},
        {"close_reminders_sent": True},
        {"close_reminders_sent": 1.0},
        {"prev_modes": ["cool"]},
        {"prev_modes": {"zone_a": 1}},
        {"prev_modes": {1: "cool"}},
    ],
)
def test_from_dict_malformed_gives_fresh_state(change):
    data = _good_dict() | change
    m = WindowMachine.from_dict(data)
    assert m.to_dict() == WindowMachine().to_dict()


@pytest.mark.parametrize("data", [None, "open", 5, [], {}, {"state": "open"}])
def test_from_dict_not_a_full_mapping_gives_fresh_state(data):
    assert WindowMachine.from_dict(data).to_dict() == WindowMachine().to_dict()


@pytest.mark.parametrize(
    "key",
    [
        "state",
        "snooze_until",
        "notified_this_spell",
        "close_reminders_sent",
        "last_close_notice",
        "forgotten_reminded",
        "prev_modes",
        "opened_at",
    ],
)
def test_from_dict_missing_key_gives_fresh_state(key):
    data = _good_dict()
    del data[key]
    assert WindowMachine.from_dict(data).to_dict() == WindowMachine().to_dict()


def test_from_dict_converts_times_to_utc_and_ignores_extra_keys():
    data = _good_dict()
    data["opened_at"] = T0.isoformat()  # -04:00
    data["future_field"] = 1
    m = WindowMachine.from_dict(data)
    assert m.opened_at == T0
    assert m.opened_at.tzinfo is UTC
    assert m.state == "open"
    assert m.close_reminders_sent == 1


def test_from_dict_closed_state():
    m = WindowMachine()
    _tick(m, T0, favorable=True)
    restored = WindowMachine.from_dict(m.to_dict())
    assert restored.state == "closed"
    assert restored.notified_this_spell is True


def test_clock_moving_backwards():
    m = _opened(T0 + HOUR)
    assert _tick(m, T0 + HOUR, reason=CLOSE_RAIN) == [("notify_close", 0)]
    # The clock jumps back an hour: times in the future are moved to now.
    assert _tick(m, T0, reason=CLOSE_RAIN) == []
    assert m.last_close_notice == T0.astimezone(UTC)
    assert m.opened_at == T0.astimezone(UTC)
    assert _tick(m, T0 + 30 * MIN, reason=CLOSE_RAIN) == [("notify_close", 1)]
    # A snooze more than 3 hours away is cut back to 3 hours from now.
    m = WindowMachine()
    m.on_user("NOT_NOW", T0 + 10 * HOUR)
    assert _tick(m, T0, favorable=True) == []
    assert m.snooze_until == (T0 + 3 * HOUR).astimezone(UTC)
    assert _tick(m, T0 + 3 * HOUR, favorable=True) == [NOTIFY_OPEN]


def test_tick_validation():
    m = WindowMachine()
    with pytest.raises(ValueError, match="now_local"):
        _tick(m, T0.replace(tzinfo=None))
    with pytest.raises(ValueError, match="favorable"):
        _tick(m, T0, favorable=1)
    with pytest.raises(ValueError, match="close_reason"):
        _tick(m, T0, reason=5)
    with pytest.raises(ValueError, match="sensors_mode"):
        _tick(m, T0, sensors_mode=None)
    with pytest.raises(ValueError, match="sensors_open"):
        _tick(m, T0, sensors_mode=True, sensors_open="on")
    # numpy bools are accepted.
    assert _tick(m, T0, favorable=np.True_, sensors_mode=np.False_) == [NOTIFY_OPEN]
    assert _tick(m, T0, sensors_mode=np.True_, sensors_open=np.True_) == [PAUSE_HVAC]
    assert m.state == "open"


def test_on_user_validation():
    m = WindowMachine()
    with pytest.raises(ValueError, match="action"):
        m.on_user("opened", T0)
    with pytest.raises(ValueError, match="action"):
        m.on_user(None, T0)
    with pytest.raises(ValueError, match="now_local"):
        m.on_user("OPENED", T0.replace(tzinfo=None))
    with pytest.raises(ValueError, match="sensors_mode"):
        m.on_user("OPENED", T0, sensors_mode="yes")
    assert m.state == "closed"


def test_failed_validation_changes_nothing():
    m = _opened()
    before = m.to_dict()
    with pytest.raises(ValueError):
        _tick(m, T0 + HOUR, reason=CLOSE_RAIN, sensors_open="on", sensors_mode=True)
    assert m.to_dict() == before


def test_times_near_the_end_of_the_calendar_do_not_overflow():
    late = datetime(9999, 12, 31, 23, 0, tzinfo=UTC)
    forecast = [_point(late, 74.0)]
    s = S_NO_QUIET
    assert open_favorable(late, forecast, [_zone()], s, UNIT_F, True, True) == (
        True,
        REASON_COOL,
    )
    assert close_reason(late, forecast, [OPEN_ZONE], s, UNIT_F) is None
    m = WindowMachine()
    assert m.on_user("NOT_NOW", late) == []
    assert m.snooze_until == datetime.max.replace(tzinfo=UTC)
    assert _tick(m, late, favorable=True) == []
    assert WindowMachine.from_dict(m.to_dict()).snooze_until == m.snooze_until
    m = _opened(late - HOUR)
    assert _tick(m, late) == [NOTIFY_FORGOTTEN]


def test_times_near_the_start_of_the_calendar_do_not_overflow():
    early = datetime(1, 1, 1, 1, 0, tzinfo=UTC)
    forecast = [_point(early, 74.0)]
    assert open_favorable(early, forecast, [_zone()], S_NO_QUIET, UNIT_F, True, True) == (
        True,
        REASON_COOL,
    )
    assert close_reason(early, forecast, [OPEN_ZONE], S_NO_QUIET, UNIT_F) is None

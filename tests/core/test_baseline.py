"""Tests for the baseline schedules (plain thermostat and dehumidifier) and steps."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.comfort_optimizer.core.baseline import (
    BaselineSchedule,
    DehumPoint,
    DehumSchedule,
    SetpointPoint,
    baseline_dehum_step,
    baseline_step,
    derive_dehum_schedule,
    derive_schedule,
)
from custom_components.comfort_optimizer.core.humidity import predict_rh
from custom_components.comfort_optimizer.core.types import (
    ComfortSettings,
    HumidityParams,
    ThermalParams,
)
from custom_components.comfort_optimizer.core.validation import UNIT_F

LIMITS = ComfortSettings()
NY = ZoneInfo("America/New_York")
HOUR = timedelta(hours=1)
# 2026-12-07 is a Monday.
MON = datetime(2026, 12, 7, tzinfo=UTC)
SAT = MON + timedelta(days=5)
FREE_DAYS = (False, True)


def _at(day: datetime, hour: float) -> datetime:
    return day + timedelta(hours=hour)


def _cool(t: datetime, high: float | None) -> SetpointPoint:
    return SetpointPoint(t, "cool", None, high)


def _off(t: datetime) -> SetpointPoint:
    return SetpointPoint(t, "off", None, None)


def _params(**overrides) -> ThermalParams:
    values = {
        "a": 0.1,
        "g": 0.0,
        "c_cool": -2.0,
        "c_heat": 2.0,
        "max_cool_kwh": 1.0,
        "max_heat_kwh": 1.0,
        "rmse": 0.5,
        "n_samples": 700,
        "low_confidence": False,
        "fitted_at": MON,
    }
    values.update(overrides)
    return ThermalParams(**values)


def test_derive_weekday_hour_median():
    # Hour 14 on three weekdays has setpoints 72, 74 and 80 (an hour each).
    points = []
    for day, value in enumerate((72.0, 80.0, 74.0)):
        d = MON + timedelta(days=day)
        points += [_cool(_at(d, 14), value), _off(_at(d, 15))]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=3), UTC)
    assert s.cool[(False, 14)] == 74.0
    assert s.cool_fallback is False
    assert s.source_start == MON
    assert s.source_end == MON + timedelta(days=3)


def test_weekend_and_weekday_are_separate_cells():
    points = [
        _cool(_at(MON, 10), 72.0),
        _off(_at(MON, 11)),
        _cool(_at(SAT, 10), 80.0),
        _off(_at(SAT, 11)),
    ]
    s = derive_schedule(points, LIMITS, MON, SAT + timedelta(days=1), UTC)
    assert s.cool[(False, 10)] == 72.0
    assert s.cool[(True, 10)] == 80.0


def test_heat_cool_mode_feeds_both():
    points = [SetpointPoint(MON, "heat_cool", 68.0, 76.0)]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool[(False, 5)] == 76.0
    assert s.heat[(False, 5)] == 68.0
    assert not s.cool_fallback and not s.heat_fallback


def test_single_setpoint_modes_feed_only_their_side():
    points = [
        SetpointPoint(_at(MON, 0), "cool", 75.0, 75.0),
        SetpointPoint(_at(MON, 12), "heat", 66.0, 66.0),
    ]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool[(False, 3)] == 75.0
    assert s.heat[(False, 15)] == 66.0
    # The cool point stopped feeding at 12:00, so the heat median covers 12-24 only.
    assert set(s.heat.values()) == {66.0}
    assert set(s.cool.values()) == {75.0}


@pytest.mark.parametrize("mode", ["off", "unavailable", "unknown", "dry", "fan_only"])
def test_off_and_unavailable_ignored(mode):
    points = [
        SetpointPoint(MON, mode, 50.0, 90.0),
        _cool(_at(MON, 10), 76.0),
        _off(_at(MON, 11)),
    ]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool[(False, 10)] == 76.0
    assert set(s.cool.values()) == {76.0}
    assert s.heat_fallback is True


def test_auto_counts_like_heat_cool():
    s = derive_schedule(
        [SetpointPoint(MON, "auto", 69.0, 77.0)], LIMITS, MON, MON + HOUR, UTC
    )
    assert s.cool[(False, 0)] == 77.0
    assert s.heat[(False, 0)] == 69.0


def test_contributing_point_without_needed_value_adds_nothing():
    s = derive_schedule([_cool(MON, None)], LIMITS, MON, MON + HOUR, UTC)
    assert s.cool_fallback is True
    assert s.cool[(False, 0)] == LIMITS.max_temp


def test_missing_heat_falls_back_to_limits():
    points = [_cool(MON, 75.0)]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.heat_fallback is True
    assert s.cool_fallback is False
    assert len(s.heat) == 48
    assert set(s.heat.values()) == {LIMITS.min_temp_awake}


def test_missing_cool_falls_back_to_limits():
    points = [SetpointPoint(MON, "heat", 68.0, 68.0)]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool_fallback is True
    assert set(s.cool.values()) == {LIMITS.max_temp}
    assert s.heat_fallback is False


def test_empty_cell_uses_mode_median():
    points = [_cool(_at(MON, 10), 75.0), _cool(_at(MON, 11), 71.0), _off(_at(MON, 12))]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool[(False, 10)] == 75.0
    assert s.cool[(False, 11)] == 71.0
    # No data at all in these cells: the median over all hours (71 and 75 tie:
    # the lower middle value wins).
    assert s.cool[(False, 3)] == 71.0
    assert s.cool[(True, 20)] == 71.0
    assert s.cool_fallback is False


def test_median_is_time_weighted():
    # In hour 10: 70 for 15 minutes, then 80 for 45 minutes.
    points = [
        _cool(_at(MON, 10), 70.0),
        _cool(_at(MON, 10.25), 80.0),
        _off(_at(MON, 11)),
    ]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert s.cool[(False, 10)] == 80.0


def test_interval_spanning_midnight_and_hours_feeds_each_cell():
    # 75 from Monday 22:30 to Tuesday 01:30, then 60 until the window ends at 02:00.
    points = [
        _cool(_at(MON, 22.5), 75.0),
        _cool(_at(MON, 25.5), 60.0),
    ]
    s = derive_schedule(points, LIMITS, MON, _at(MON, 26), UTC)
    assert s.cool[(False, 22)] == 75.0
    assert s.cool[(False, 23)] == 75.0
    assert s.cool[(False, 0)] == 75.0
    # Hour 1: half an hour of 75 and half an hour of 60 tie; the lower wins.
    assert s.cool[(False, 1)] == 60.0


def test_point_before_start_holds_into_window():
    points = [_cool(MON - timedelta(days=3), 73.0)]
    s = derive_schedule(points, LIMITS, MON, MON + HOUR, UTC)
    assert s.cool[(False, 0)] == 73.0
    assert s.cool_fallback is False


def test_points_after_end_and_unsorted_input_are_handled():
    points = [
        _off(_at(MON, 11)),
        _cool(_at(MON, 10), 76.0),
        _cool(_at(MON, 30), 50.0),
    ]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), UTC)
    assert set(s.cool.values()) == {76.0}


def test_dst_hours_bucket_by_local_wall_clock():
    # 2026-11-01: clocks go back at 02:00 EDT to 01:00 EST (local hour 1 repeats).
    start = datetime(2026, 11, 1, 4, 0, tzinfo=UTC)  # 00:00 EDT
    points = [
        _cool(start, 70.0),
        _cool(datetime(2026, 11, 1, 6, 0, tzinfo=UTC), 80.0),  # 01:00 EST
        _off(datetime(2026, 11, 1, 9, 0, tzinfo=UTC)),  # 04:00 EST
    ]
    s = derive_schedule(points, LIMITS, start, datetime(2026, 11, 1, 9, 0, tzinfo=UTC), NY)
    # 2026-11-01 is a Sunday.
    assert s.cool[(True, 0)] == 70.0
    assert s.cool[(True, 1)] == 70.0  # one hour of 70 and one of 80: lower wins
    assert s.cool[(True, 2)] == 80.0
    assert s.cool[(True, 3)] == 80.0


def test_empty_and_degenerate_input_falls_back():
    for pts, start, end in (
        ([], MON, MON + HOUR),
        ([_cool(MON, 75.0)], MON, MON),
        ([_cool(MON, 75.0)], MON + HOUR, MON),
    ):
        s = derive_schedule(pts, LIMITS, start, end, UTC)
        assert s.cool_fallback and s.heat_fallback
        assert set(s.cool.values()) == {LIMITS.max_temp}
        assert set(s.heat.values()) == {LIMITS.min_temp_awake}
        assert len(s.cool) == len(s.heat) == 48


def test_single_point_covers_whole_window():
    s = derive_schedule([_cool(_at(MON, 5), 74.0)], LIMITS, MON, MON + timedelta(days=1), UTC)
    assert set(s.cool.values()) == {74.0}
    assert s.cool_fallback is False


def test_schedule_round_trips_dict():
    points = [SetpointPoint(MON, "heat_cool", 68.0, 76.0)]
    s = derive_schedule(points, LIMITS, MON, MON + timedelta(days=1), NY)
    raw = json.loads(json.dumps(s.to_dict()))
    assert BaselineSchedule.from_dict(raw) == s
    assert BaselineSchedule.from_dict(s.to_dict()) == s


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "x",
        {},
        {"cool": {"bad": 1.0}},
        {"cool": {"0:5": "hot"}, "heat": {}, "cool_fallback": False,
         "heat_fallback": False, "source_start": "2026-12-07T00:00:00+00:00",
         "source_end": "2026-12-08T00:00:00+00:00"},
        {"cool": {"0:99": 70.0}, "heat": {}, "cool_fallback": False,
         "heat_fallback": False, "source_start": "2026-12-07T00:00:00+00:00",
         "source_end": "2026-12-08T00:00:00+00:00"},
        {"cool": {"0:5": 70.0}, "heat": {}, "cool_fallback": False,
         "heat_fallback": False, "source_start": "nonsense",
         "source_end": "2026-12-08T00:00:00+00:00"},
    ],
)
def test_schedule_from_garbage_raises_value_error(raw):
    with pytest.raises(ValueError):
        BaselineSchedule.from_dict(raw)
    with pytest.raises(ValueError):
        DehumSchedule.from_dict(raw)


def test_baseline_step_cools_to_setpoint_and_caps_at_max():
    p = _params()
    # Free-running: stays at 80. Cooling to 79 needs 0.5 kWh (c_cool -2).
    e_cool, e_heat, t_next = baseline_step(p, 80.0, 80.0, 79.0, 70.0)
    assert e_cool == pytest.approx(0.5)
    assert e_heat == 0.0
    assert t_next == pytest.approx(79.0)
    # Cooling to 75 would need 2.5 kWh: capped at max_cool_kwh = 1.
    e_cool, e_heat, t_next = baseline_step(p, 80.0, 80.0, 75.0, 70.0)
    assert e_cool == 1.0
    assert t_next == pytest.approx(78.0)


def test_baseline_step_heats_to_setpoint_and_caps_at_max():
    p = _params()
    e_cool, e_heat, t_next = baseline_step(p, 68.0, 68.0, 80.0, 69.0)
    assert (e_cool, e_heat) == (0.0, pytest.approx(0.5))
    assert t_next == pytest.approx(69.0)
    e_cool, e_heat, t_next = baseline_step(p, 68.0, 68.0, 80.0, 75.0)
    assert e_heat == 1.0
    assert t_next == pytest.approx(70.0)


def test_baseline_step_idle_inside_band():
    p = _params()
    e_cool, e_heat, t_next = baseline_step(p, 72.0, 72.0, 76.0, 70.0)
    assert (e_cool, e_heat) == (0.0, 0.0)
    assert t_next == pytest.approx(72.0)


def test_missing_coefficient_never_nan():
    cases = [
        _params(c_cool=0.0),
        _params(c_cool=float("nan")),
        _params(c_cool=float("inf")),
        _params(max_cool_kwh=None),
        _params(max_cool_kwh=0.0),
        _params(max_cool_kwh=float("nan")),
    ]
    for p in cases:
        e_cool, e_heat, t_next = baseline_step(p, 85.0, 85.0, 75.0, 70.0)
        assert e_cool == 0.0, p
        assert e_heat == 0.0
        assert math.isfinite(t_next)
        assert t_next == pytest.approx(85.0)
    heat_cases = [
        _params(c_heat=0.0),
        _params(c_heat=None),
        _params(max_heat_kwh=None),
        _params(max_heat_kwh=0.0),
    ]
    for p in heat_cases:
        e_cool, e_heat, t_next = baseline_step(p, 60.0, 60.0, 80.0, 70.0)
        assert (e_cool, e_heat) == (0.0, 0.0), p
        assert t_next == pytest.approx(60.0)


def test_wrong_sign_coefficient_never_gives_negative_energy():
    p = _params(c_cool=2.0)  # physically wrong: "cooling" would warm the house
    e_cool, _, _ = baseline_step(p, 85.0, 85.0, 75.0, 70.0)
    assert e_cool == 0.0


def _dp(t, on, target):
    return DehumPoint(t, on, target)


def test_dehum_schedule_target_and_on_per_hour():
    points = [
        _dp(_at(MON, 20), True, 50.0),
        _dp(_at(MON, 21), False, 55.0),
        _dp(_at(MON, 22), True, 60.0),
    ]
    end = MON + timedelta(days=1)
    s = derive_dehum_schedule(points, MON, end, UTC)
    assert s is not None
    assert s.on[(False, 20)] is True
    assert s.target[(False, 20)] == 50.0
    assert s.on[(False, 21)] is False
    assert s.target[(False, 21)] == 55.0
    assert s.on[(False, 22)] is True
    assert s.source_start == MON and s.source_end == end
    assert len(s.on) == len(s.target) == 48


def test_dehum_on_needs_half_of_the_hour():
    points = [
        _dp(_at(MON, 10), True, 50.0),
        _dp(_at(MON, 10.5), False, 50.0),
        _dp(_at(MON, 11), False, 50.0),
    ]
    s = derive_dehum_schedule(points, MON, MON + timedelta(days=1), UTC)
    assert s.on[(False, 10)] is True  # exactly half on counts


def test_dehum_empty_cells_use_overall_values():
    points = [
        _dp(_at(MON, 10), True, 48.0),
        _dp(_at(MON, 11), False, 52.0),
        _dp(_at(MON, 12), None, None),
    ]
    s = derive_dehum_schedule(points, MON, MON + timedelta(days=1), UTC)
    # Hour 10 on (1 h), hour 11 off (1 h): overall on-time is exactly half.
    assert s.on[(True, 5)] is True
    assert s.target[(True, 5)] == 48.0  # lower of 48 and 52
    assert s.target[(False, 12)] == 48.0  # no data in this cell


def test_dehum_none_values_contribute_nothing():
    points = [_dp(MON, True, None), _dp(_at(MON, 1), None, 50.0)]
    # on has data, target has data, though never in the same point.
    s = derive_dehum_schedule(points, MON, MON + timedelta(days=1), UTC)
    assert s is not None
    assert s.on[(False, 0)] is True
    assert s.target[(False, 1)] == 50.0


def test_dehum_schedule_none_without_history():
    end = MON + timedelta(days=1)
    assert derive_dehum_schedule([], MON, end, UTC) is None
    assert derive_dehum_schedule([_dp(MON, None, None)], MON, end, UTC) is None
    assert derive_dehum_schedule([_dp(MON, True, 50.0)], MON, MON, UTC) is None
    # No target anywhere: a baseline without a target is unusable.
    assert derive_dehum_schedule([_dp(MON, True, None)], MON, end, UTC) is None


def test_dehum_schedule_round_trips_dict():
    points = [_dp(MON, True, 50.0), _dp(_at(MON, 12), False, 56.5)]
    s = derive_dehum_schedule(points, MON, MON + timedelta(days=1), NY)
    raw = json.loads(json.dumps(s.to_dict()))
    assert DehumSchedule.from_dict(raw) == s


def _hp() -> HumidityParams:
    return HumidityParams(k_out=0.1, k_cool=-1.0, k_dehum=-2.0, rmse=1.0, n_samples=700)


def test_baseline_dehum_runs_above_target_only():
    hp = _hp()
    e, rh_next = baseline_dehum_step(hp, 60.0, 74.0, 55.0, 0.1, 50.0, True, 0.25, UNIT_F)
    assert e == 0.25
    assert rh_next == pytest.approx(predict_rh(hp, 60.0, 74.0, 55.0, 0.1, 0.25, UNIT_F))
    # At or below the target it does not run.
    e, rh_next = baseline_dehum_step(hp, 50.0, 74.0, 55.0, 0.1, 50.0, True, 0.25, UNIT_F)
    assert e == 0.0
    assert rh_next == pytest.approx(predict_rh(hp, 50.0, 74.0, 55.0, 0.1, 0.0, UNIT_F))


def test_baseline_dehum_off_hour_never_runs():
    hp = _hp()
    e, rh_next = baseline_dehum_step(hp, 80.0, 74.0, None, 0.0, 50.0, False, 0.25, UNIT_F)
    assert e == 0.0
    assert rh_next == pytest.approx(80.0)  # no params effect without outdoor dew or energy


def test_baseline_dehum_without_params_keeps_rh():
    e, rh_next = baseline_dehum_step(None, 70.0, 74.0, 55.0, 0.0, 50.0, True, 0.25, UNIT_F)
    assert e == 0.25
    assert rh_next == 70.0


# --- DST: points and window in a ZoneInfo (elapsed time, not wall clock) -----


def test_fall_back_repeated_hour_counts_twice_with_zoneinfo_inputs():
    # 2026-11-01 (a Sunday): 01:00 happens twice. 70 holds from 00:00 EDT to the
    # second 01:00 (fold=1, EST): two elapsed hours; 80 holds for the next three.
    start = datetime(2026, 11, 1, 0, 0, tzinfo=NY)
    second_one = datetime(2026, 11, 1, 1, 0, fold=1, tzinfo=NY)
    end = datetime(2026, 11, 1, 4, 0, tzinfo=NY)
    points = [_cool(start, 70.0), _cool(second_one, 80.0), _off(end)]
    s = derive_schedule(points, LIMITS, start, end, NY)
    assert s.cool[(True, 0)] == 70.0
    # Hour 1: one elapsed hour of 70 (EDT) and one of 80 (EST) tie; lower wins.
    assert s.cool[(True, 1)] == 70.0
    assert s.cool[(True, 2)] == 80.0
    assert s.cool[(True, 3)] == 80.0


def test_fall_back_hour_weights_are_elapsed_time():
    # Same day, 70 only inside the first 01:00 hour and 80 inside the second,
    # plus 80 for hour 2: hour 1 holds one hour of each, hour 2 one of 80.
    start = datetime(2026, 11, 1, 1, 0, tzinfo=NY)
    second_one = datetime(2026, 11, 1, 1, 0, fold=1, tzinfo=NY)
    end = datetime(2026, 11, 1, 2, 0, tzinfo=NY)  # 02:00 EST, two elapsed hours
    points = [_cool(start, 70.0), _cool(second_one, 80.0), _cool(end, 90.0)]
    s = derive_schedule(points, LIMITS, start, end, NY)
    # Elapsed: 70 for 1 h, 80 for 1 h (both in local hour 1), nothing in hour 2.
    assert s.cool[(True, 1)] == 70.0
    assert s.cool[(True, 2)] == 70.0  # empty cell: overall median (tie, lower)


def test_spring_forward_gap_is_not_counted_with_zoneinfo_inputs():
    # 2026-03-08 (a Sunday): 02:00-03:00 does not exist. The window is three
    # elapsed hours: 00:00 and 01:00 (EST), then 03:00 (EDT), one value each.
    start = datetime(2026, 3, 8, 0, 0, tzinfo=NY)
    end = datetime(2026, 3, 8, 4, 0, tzinfo=NY)
    points = [
        _cool(start, 70.0),
        _cool(datetime(2026, 3, 8, 1, 0, tzinfo=NY), 80.0),
        _cool(datetime(2026, 3, 8, 3, 0, tzinfo=NY), 60.0),
        _off(end),
    ]
    s = derive_schedule(points, LIMITS, start, end, NY)
    assert s.cool[(True, 0)] == 70.0
    assert s.cool[(True, 1)] == 80.0
    assert s.cool[(True, 3)] == 60.0
    # The skipped hour has no data: overall median of one hour each (the middle).
    assert s.cool[(True, 2)] == 70.0


def test_dehum_fall_back_with_zoneinfo_inputs():
    start = datetime(2026, 11, 1, 0, 0, tzinfo=NY)
    second_one = datetime(2026, 11, 1, 1, 0, fold=1, tzinfo=NY)
    end = datetime(2026, 11, 1, 4, 0, tzinfo=NY)
    points = [_dp(start, True, 45.0), _dp(second_one, False, 60.0), _dp(end, None, None)]
    s = derive_dehum_schedule(points, start, end, NY)
    assert s.on[(True, 0)] is True
    assert s.target[(True, 0)] == 45.0
    # Hour 1: one elapsed hour on (EDT) and one off (EST): exactly half is on.
    assert s.on[(True, 1)] is True
    assert s.target[(True, 1)] == 45.0
    assert s.on[(True, 3)] is False
    assert s.target[(True, 3)] == 60.0


# --- Stored schedules must be complete and strict ----------------------------


def _full_cells(value):
    return {f"{w}:{h}": value for w in (0, 1) for h in range(24)}


def _good_baseline_raw():
    return {
        "cool": _full_cells(76.0),
        "heat": _full_cells(68.0),
        "cool_fallback": False,
        "heat_fallback": False,
        "source_start": "2026-12-07T00:00:00+00:00",
        "source_end": "2026-12-08T00:00:00+00:00",
    }


def _good_dehum_raw():
    return {
        "target": _full_cells(50.0),
        "on": _full_cells(True),
        "source_start": "2026-12-07T00:00:00+00:00",
        "source_end": "2026-12-08T00:00:00+00:00",
    }


def test_good_raw_dicts_load():
    assert len(BaselineSchedule.from_dict(_good_baseline_raw()).cool) == 48
    assert len(DehumSchedule.from_dict(_good_dehum_raw()).on) == 48


@pytest.mark.parametrize("field", ["cool", "heat"])
@pytest.mark.parametrize("damage", ["empty", "47"])
def test_baseline_from_dict_needs_all_48_cells(field, damage):
    raw = _good_baseline_raw()
    if damage == "empty":
        raw[field] = {}
    else:
        del raw[field]["1:23"]
    with pytest.raises(ValueError):
        BaselineSchedule.from_dict(raw)


@pytest.mark.parametrize("field", ["target", "on"])
@pytest.mark.parametrize("damage", ["empty", "47"])
def test_dehum_from_dict_needs_all_48_cells(field, damage):
    raw = _good_dehum_raw()
    if damage == "empty":
        raw[field] = {}
    else:
        del raw[field]["0:0"]
    with pytest.raises(ValueError):
        DehumSchedule.from_dict(raw)


@pytest.mark.parametrize(
    "bad_key",
    [" 5", "+5", "0: 5", "0:+5", "0:5 ", "0:05", "00:5", "2:5", "0:24", "0:-1", "0:\u0665"],
)
def test_from_dict_keys_are_strict(bad_key):
    raw = _good_baseline_raw()
    del raw["cool"]["0:5"]
    raw["cool"][bad_key] = 70.0
    with pytest.raises(ValueError):
        BaselineSchedule.from_dict(raw)
    dehum = _good_dehum_raw()
    del dehum["on"]["0:5"]
    dehum["on"][bad_key] = True
    with pytest.raises(ValueError):
        DehumSchedule.from_dict(dehum)


def test_round_trip_keeps_the_instant_of_zoneinfo_times():
    start = datetime(2026, 11, 1, 0, 0, tzinfo=NY)
    end = datetime(2026, 11, 2, 0, 0, tzinfo=NY)
    s = derive_schedule([SetpointPoint(start, "cool", None, 75.0)], LIMITS, start, end, NY)
    back = BaselineSchedule.from_dict(json.loads(json.dumps(s.to_dict())))
    # tzinfo identity is NOT preserved (a fixed offset comes back), only the instant.
    assert back.source_start == s.source_start
    assert back.source_end == s.source_end
    assert back.source_end - back.source_start == timedelta(hours=25)


# --- baseline_step guards ---------------------------------------------------


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("position", range(4))
def test_baseline_step_non_finite_inputs_run_nothing(bad, position):
    args = [85.0, 85.0, 75.0, 70.0]
    args[position] = bad
    e_cool, e_heat, t_next = baseline_step(_params(), *args)
    assert (e_cool, e_heat) == (0.0, 0.0)
    # t_next is t_in exactly as given (possibly non-finite itself).
    assert t_next == args[0] or (math.isnan(bad) and position == 0 and math.isnan(t_next))


def test_baseline_step_inverted_band_cools_first():
    # Free-running 80, "cool above 70" and "heat below 85" both apply: cooling wins.
    e_cool, e_heat, t_next = baseline_step(_params(), 80.0, 80.0, 70.0, 85.0)
    assert e_cool == 1.0  # capped at max_cool_kwh
    assert e_heat == 0.0
    assert t_next == pytest.approx(78.0)


def test_baseline_step_with_warm_stored_heat_heats_less():
    p = _params(b=0.1)
    _, plain, _ = baseline_step(p, 68.0, 68.0, 80.0, 69.0)
    _, warm, t_next = baseline_step(p, 68.0, 68.0, 80.0, 69.0, mass=73.0)
    assert plain == pytest.approx(0.5)
    assert warm == pytest.approx(0.25)
    assert t_next == pytest.approx(69.0)

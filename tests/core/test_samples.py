"""Tests for resampling HA state history into fixed 15-minute samples."""

from __future__ import annotations

import dataclasses
import math
import time
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from custom_components.comfort_optimizer.core.psychro import dew_point
from custom_components.comfort_optimizer.core.samples import ResampleRoles, resample
from custom_components.comfort_optimizer.core.types import Sample
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

T0 = datetime(2026, 7, 1, tzinfo=UTC)
STEP = timedelta(minutes=15)

T_IN = "sensor.test_t_in"
T_IN_2 = "sensor.test_t_in_2"
T_OUT = "sensor.test_t_out"
RH_IN = "sensor.test_rh_in"
RH_IN_2 = "sensor.test_rh_in_2"
RH_OUT = "sensor.test_rh_out"
DEW_OUT = "sensor.test_dew_out"
HVAC = "climate.test_hvac"
POWER = "sensor.test_hvac_power"
DEHUM_STATE = "humidifier.test_dehum"
DEHUM_POWER = "sensor.test_dehum_power"
OCC = "binary_sensor.test_occupancy"
OCC_2 = "binary_sensor.test_occupancy_2"


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def roles(**overrides) -> ResampleRoles:
    base = {"t_in": [T_IN], "t_out": T_OUT, "hvac_action": HVAC, "unit": UNIT_F}
    base.update(overrides)
    return ResampleRoles(**base)


def base_raw(**extra) -> dict:
    """Constant 72 inside and 85 outside from T0 onwards, plus `extra` series."""
    raw = {T_IN: [(at(0), "72")], T_OUT: [(at(0), "85")]}
    raw.update(extra)
    return raw


def run(raw, r=None, minutes: float = 15, start: datetime = T0) -> list[Sample]:
    return resample(raw, r or roles(), start, start + timedelta(minutes=minutes))


def one(raw, r=None) -> Sample:
    samples = run(raw, r)
    assert len(samples) == 1
    return samples[0]


# --- Types ---


def test_sample_is_frozen():
    s = Sample(T0, 72.0, 85.0, 0.0, 0.0, None, None, 0.0, None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.t_in = 70.0  # type: ignore[misc]


# --- Step-function semantics ---


def test_single_state_holds_for_the_whole_window_not_just_the_fill():
    samples = run(base_raw(), minutes=6 * 60)
    assert len(samples) == 24
    assert all(s.t_in == 72 and s.t_out == 85 for s in samples)


def test_state_in_force_before_start_is_used():
    raw = {T_IN: [(T0 - timedelta(days=1), "71")], T_OUT: [(T0 - timedelta(hours=3), "80")]}
    s = one(raw)
    assert (s.t_in, s.t_out) == (71, 80)


def test_no_value_before_the_first_numeric_state():
    raw = base_raw()
    raw[T_IN] = [(at(60), "72")]
    samples = run(raw, minutes=120)
    assert [s.t for s in samples] == [at(60), at(75), at(90), at(105)]


def test_time_weighted_average_within_a_step():
    raw = base_raw()
    raw[T_IN] = [(at(0), "70"), (at(5), "74")]
    assert one(raw).t_in == pytest.approx((70 * 5 + 74 * 10) / 15)


def test_average_uses_only_the_covered_part_of_the_step():
    raw = base_raw()
    raw[T_IN] = [(at(10), "73")]
    assert one(raw).t_in == 73


def test_unsorted_raw_is_sorted():
    raw = base_raw()
    raw[T_IN] = [(at(5), "74"), (at(0), "70")]
    assert one(raw).t_in == pytest.approx((70 * 5 + 74 * 10) / 15)


def test_equal_timestamps_keep_the_later_entry():
    raw = base_raw()
    raw[T_IN] = [(at(0), "60"), (at(0), "70")]
    assert one(raw).t_in == 70


def test_naive_raw_timestamps_are_skipped():
    raw = base_raw()
    raw[T_IN] = [(datetime(2026, 7, 1), "60"), (at(0), "70")]
    assert one(raw).t_in == 70


def test_non_tuple_or_non_datetime_entries_are_skipped():
    raw = base_raw()
    raw[T_IN] = [None, ("2026-07-01T00:00:00+00:00", "60"), (at(0),), (at(0), "70")]
    assert one(raw).t_in == 70


# --- Gaps and the 30-minute forward fill ---


def test_45_minute_outage_drops_steps_after_the_30_minute_fill():
    raw = base_raw()
    raw[T_IN] = [(at(0), "72"), (at(60), "unavailable"), (at(105), "73")]
    samples = run(raw, minutes=150)
    times = [s.t for s in samples]
    assert at(60) in times and at(75) in times  # inside the fill
    assert at(90) not in times  # fill ended at 01:30, no value until 01:45
    assert at(105) in times
    by_t = {s.t: s.t_in for s in samples}
    assert by_t[at(75)] == 72
    assert by_t[at(105)] == 73


def test_fill_ending_mid_step_averages_the_covered_part():
    raw = base_raw()
    raw[T_IN] = [(at(0), "72"), (at(20), "unavailable"), (at(55), "76")]
    by_t = {s.t: s.t_in for s in run(raw, minutes=60)}
    # Fill covers 00:20-00:50; step 00:45 has 72 for 5 min and 76 for 5 min.
    assert by_t[at(45)] == pytest.approx(74)
    assert by_t[at(30)] == 72


def test_consecutive_non_numeric_states_form_one_gap():
    raw = base_raw()
    raw[T_IN] = [(at(0), "72"), (at(15), "unavailable"), (at(30), "unknown"), (at(90), "74")]
    times = [s.t for s in run(raw, minutes=120)]
    # The gap started at 00:15, so the fill ends at 00:45 (not 01:00).
    assert at(30) in times
    assert at(45) not in times and at(60) not in times and at(75) not in times
    assert at(90) in times


@pytest.mark.parametrize(
    "bad",
    ["unavailable", "unknown", "", "nan", "NaN", "inf", "-inf", "garbage", "72 F", None, True],
)
def test_non_numeric_states_are_gaps(bad):
    raw = base_raw()
    raw[T_IN] = [(at(0), "72"), (at(15), bad), (at(120), "74")]
    times = [s.t for s in run(raw, minutes=135)]
    assert times == [at(0), at(15), at(30), at(120)]


@pytest.mark.parametrize("bad", ["unknown", "", "nan", "garbage"])
def test_non_numeric_first_state_gives_no_value(bad):
    raw = base_raw()
    raw[T_IN] = [(at(0), bad), (at(30), "72")]
    assert [s.t for s in run(raw, minutes=45)] == [at(30)]


def test_missing_t_in_key_gives_empty_list():
    raw = {T_OUT: [(at(0), "85")]}
    assert run(raw, minutes=120) == []


def test_missing_t_out_key_gives_empty_list():
    raw = {T_IN: [(at(0), "72")]}
    assert run(raw, minutes=120) == []


def test_t_out_gap_beyond_fill_drops_steps():
    raw = base_raw()
    raw[T_OUT] = [(at(0), "85"), (at(15), "unknown")]
    assert [s.t for s in run(raw, minutes=90)] == [at(0), at(15), at(30)]


def test_unhashable_states_do_not_raise():
    raw = base_raw(
        **{
            HVAC: [(at(0), ["cooling"])],
            OCC: [(at(0), {"on": 1})],
            DEHUM_STATE: [(at(0), ["on"])],
            POWER: [(at(0), [1000])],
        }
    )
    r = roles(
        occupancy=[OCC],
        dehum_state=DEHUM_STATE,
        dehum_rated_w=500.0,
        power=POWER,
        power_kind="W",
        rated_kw=2.0,
    )
    s = one(raw, r)
    assert (s.e_cool, s.e_heat, s.e_dehum, s.occupied) == (0, 0, 0, False)


@pytest.mark.parametrize("series", [5, None, "72", {"a": 1}, 7.5])
def test_series_that_is_not_a_list_or_tuple_counts_as_missing(series):
    raw = base_raw()
    raw[T_IN] = series
    assert run(raw, minutes=60) == []
    raw = base_raw(**{RH_IN: series, POWER: series, OCC: series})
    s = one(raw, roles(rh_in=[RH_IN], power=POWER, power_kind="W", occupancy=[OCC]))
    assert (s.rh_in, s.e_cool, s.occupied) == (None, 0, False)


def test_tuple_series_is_accepted():
    raw = base_raw()
    raw[T_IN] = ((at(0), "70"),)
    assert one(raw).t_in == 70


# --- Several indoor sensors ---


def test_two_indoor_sensors_are_averaged():
    raw = base_raw()
    raw[T_IN] = [(at(0), "70")]
    raw[T_IN_2] = [(at(0), "72")]
    assert one(raw, roles(t_in=[T_IN, T_IN_2])).t_in == 71


def test_unavailable_indoor_sensor_is_skipped():
    raw = base_raw()
    raw[T_IN] = [(at(0), "70")]
    raw[T_IN_2] = [(at(0), "unavailable")]
    assert one(raw, roles(t_in=[T_IN, T_IN_2])).t_in == 70


def test_indoor_sensor_unavailable_beyond_fill_leaves_the_other():
    raw = base_raw()
    raw[T_IN] = [(at(0), "70")]
    raw[T_IN_2] = [(at(0), "72"), (at(15), "unavailable")]
    by_t = {s.t: s.t_in for s in run(raw, roles(t_in=[T_IN, T_IN_2]), minutes=90)}
    assert by_t[at(15)] == 71 and by_t[at(30)] == 71  # inside the fill
    assert by_t[at(45)] == 70 and by_t[at(75)] == 70


def test_indoor_sensors_weighted_by_their_own_coverage():
    raw = base_raw()
    raw[T_IN] = [(at(0), "70")]
    raw[T_IN_2] = [(at(10), "76")]  # covers 5 of the 15 minutes
    s = one(raw, roles(t_in=[T_IN, T_IN_2]))
    assert s.t_in == pytest.approx((70 * 15 + 76 * 5) / 20)


def test_key_listed_twice_is_counted_once():
    raw = base_raw(**{T_IN_2: [(at(0), "80")]})
    assert one(raw, roles(t_in=[T_IN, T_IN, T_IN_2])).t_in == 76
    raw.update({RH_IN: [(at(0), "40")], RH_IN_2: [(at(0), "60")]})
    assert one(raw, roles(rh_in=[RH_IN, RH_IN_2, RH_IN_2])).rh_in == 50


def test_indoor_sensor_missing_from_raw_is_skipped():
    raw = base_raw()
    assert one(raw, roles(t_in=[T_IN, T_IN_2])).t_in == 72


def test_rh_in_averaged_and_none_when_unconfigured_or_missing():
    raw = base_raw(**{RH_IN: [(at(0), "50")], RH_IN_2: [(at(0), "60")]})
    assert one(raw, roles(rh_in=[RH_IN, RH_IN_2])).rh_in == 55
    assert one(raw).rh_in is None
    assert one(base_raw(), roles(rh_in=[RH_IN])).rh_in is None
    unavailable = base_raw(**{RH_IN: [(at(0), "unavailable")]})
    assert one(unavailable, roles(rh_in=[RH_IN])).rh_in is None


# --- Outdoor dew point ---


def test_dew_out_sensor_is_averaged():
    raw = base_raw(**{DEW_OUT: [(at(0), "60"), (at(5), "63")]})
    assert one(raw, roles(dew_out=DEW_OUT)).dew_out == pytest.approx(62)


def test_dew_computed_from_t_out_and_rh_out():
    raw = base_raw(**{RH_OUT: [(at(0), "50")]})
    s = one(raw, roles(rh_out=RH_OUT))
    assert s.dew_out == pytest.approx(dew_point(85, 50, UNIT_F))


def test_dew_computed_in_celsius():
    raw = {T_IN: [(at(0), "22")], T_OUT: [(at(0), "25")], RH_OUT: [(at(0), "50")]}
    s = one(raw, roles(rh_out=RH_OUT, unit=UNIT_C))
    assert s.dew_out == pytest.approx(dew_point(25, 50, UNIT_C))


def test_dew_sensor_takes_priority_over_rh_out():
    raw = base_raw(**{DEW_OUT: [(at(0), "61")], RH_OUT: [(at(0), "50")]})
    assert one(raw, roles(dew_out=DEW_OUT, rh_out=RH_OUT)).dew_out == 61


def test_dew_out_none_when_unconfigured_or_missing():
    assert one(base_raw()).dew_out is None
    assert one(base_raw(), roles(rh_out=RH_OUT)).dew_out is None
    assert one(base_raw(), roles(dew_out=DEW_OUT)).dew_out is None


def test_dew_falls_back_to_rh_out_when_the_dew_sensor_has_no_value():
    raw = base_raw(
        **{
            DEW_OUT: [(at(0), "61"), (at(15), "unavailable")],
            RH_OUT: [(at(0), "50")],
        }
    )
    by_t = {s.t: s.dew_out for s in run(raw, roles(dew_out=DEW_OUT, rh_out=RH_OUT), minutes=60)}
    assert by_t[at(0)] == 61 and by_t[at(30)] == 61  # sensor value, then the fill
    assert by_t[at(45)] == pytest.approx(dew_point(85, 50, UNIT_F))  # past the fill


def test_dew_sensor_missing_from_raw_falls_back_to_rh_out():
    raw = base_raw(**{RH_OUT: [(at(0), "50")]})
    s = one(raw, roles(dew_out=DEW_OUT, rh_out=RH_OUT))
    assert s.dew_out == pytest.approx(dew_point(85, 50, UNIT_F))


@pytest.mark.parametrize("rh", ["0", "-5", "150"])
def test_out_of_range_rh_out_gives_none_not_an_exception(rh):
    raw = base_raw(**{RH_OUT: [(at(0), rh)]})
    s = one(raw, roles(rh_out=RH_OUT))
    assert s.dew_out is None


def test_out_of_range_t_out_gives_none_dew_but_keeps_the_sample():
    raw = {T_IN: [(at(0), "72")], T_OUT: [(at(0), "500")], RH_OUT: [(at(0), "50")]}
    s = one(raw, roles(rh_out=RH_OUT))
    assert s.t_out == 500 and s.dew_out is None


# --- HVAC energy ---


def test_constant_1000_w_full_cooling_step():
    raw = base_raw(**{POWER: [(at(0), "1000")], HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert s.e_cool == pytest.approx(0.25)
    assert s.e_heat == 0


def test_kw_power_is_integrated():
    raw = base_raw(**{POWER: [(at(0), "2")], HVAC: [(at(0), "heating")]})
    s = one(raw, roles(power=POWER, power_kind="kW"))
    assert s.e_heat == pytest.approx(0.5)
    assert s.e_cool == 0


def test_power_integrates_changes_within_the_step():
    raw = base_raw(**{POWER: [(at(0), "0"), (at(5), "3000")], HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert s.e_cool == pytest.approx(3.0 * 10 / 60)


def test_cumulative_wh_meter():
    raw = base_raw(**{POWER: [(at(0), "0"), (at(15), "500")], HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="Wh"))
    assert s.e_cool == pytest.approx(0.5)


def test_cumulative_kwh_meter():
    raw = base_raw(**{POWER: [(at(-30), "1200.0"), (at(7), "1200.4")], HVAC: [(at(0), "heating")]})
    s = one(raw, roles(power=POWER, power_kind="kWh"))
    assert s.e_heat == pytest.approx(0.4)


def test_meter_reset_gives_zero():
    raw = base_raw(**{POWER: [(at(0), "5000"), (at(10), "100")], HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="Wh"))
    assert s.e_cool == 0 and s.e_heat == 0


def test_meter_read_through_a_short_gap():
    raw = base_raw(
        **{
            POWER: [(at(0), "100"), (at(5), "unavailable"), (at(15), "600")],
            HVAC: [(at(0), "cooling")],
        }
    )
    s = one(raw, roles(power=POWER, power_kind="Wh"))
    assert s.e_cool == pytest.approx(0.5)


def test_meter_missing_at_a_boundary_uses_rated_fallback():
    raw = base_raw(
        **{POWER: [(at(0), "100"), (at(5), "unavailable")], HVAC: [(at(0), "cooling")]}
    )
    r = roles(power=POWER, power_kind="Wh", rated_kw=2.0)
    by_t = {s.t: s for s in run(raw, r, minutes=60)}
    assert by_t[at(0)].e_cool == 0  # 100 -> 100 (filled): measured zero
    assert by_t[at(15)].e_cool == 0  # both boundaries inside the fill
    assert by_t[at(30)].e_cool == pytest.approx(0.5)  # end 00:45 is past the fill
    assert by_t[at(45)].e_cool == pytest.approx(0.5)


def test_meter_with_both_boundaries_uses_the_difference_whatever_the_coverage():
    # Start value 100 is the fill of a gap that began at -00:28 (ends 00:02);
    # the next reading arrives at 00:14. Coverage is 3 of 15 minutes, but both
    # boundary values exist, so the measured difference is used, not rated.
    raw = base_raw(
        **{
            POWER: [(at(-29), "100"), (at(-28), "unavailable"), (at(14), "600")],
            HVAC: [(at(0), "cooling")],
        }
    )
    s = one(raw, roles(power=POWER, power_kind="Wh", rated_kw=4.0))
    assert s.e_cool == pytest.approx(0.5)


def test_meter_missing_without_rated_gives_zero():
    raw = base_raw(**{POWER: [(at(0), "unavailable")], HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="kWh"))
    assert (s.e_cool, s.e_heat) == (0, 0)


def test_power_covering_under_half_the_step_uses_rated_fallback():
    raw = base_raw(**{POWER: [(at(10), "1000")], HVAC: [(at(0), "heating")]})
    s = one(raw, roles(power=POWER, power_kind="W", rated_kw=4.0))
    assert s.e_heat == pytest.approx(1.0)


def test_power_covering_under_half_without_rated_gives_zero():
    raw = base_raw(**{POWER: [(at(10), "1000")], HVAC: [(at(0), "heating")]})
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert (s.e_cool, s.e_heat) == (0, 0)


def test_power_covering_half_the_step_counts_covered_time_only():
    raw = base_raw(**{POWER: [(at(7.5), "1000")], HVAC: [(at(0), "heating")]})
    s = one(raw, roles(power=POWER, power_kind="W", rated_kw=4.0))
    assert s.e_heat == pytest.approx(1.0 * 7.5 / 60)


def test_power_key_missing_from_raw_uses_rated_fallback():
    raw = base_raw(**{HVAC: [(at(0), "cooling")]})
    s = one(raw, roles(power=POWER, power_kind="W", rated_kw=2.0))
    assert s.e_cool == pytest.approx(0.5)


def test_runtime_fallback_rated_3_kw_half_step_heating():
    raw = base_raw(**{HVAC: [(at(0), "idle"), (at(7.5), "heating")]})
    s = one(raw, roles(rated_kw=3.0))
    assert s.e_heat == pytest.approx(0.375)
    assert s.e_cool == 0


def test_no_power_and_no_rated_gives_zero():
    raw = base_raw(**{HVAC: [(at(0), "cooling")]})
    s = one(raw)
    assert (s.e_cool, s.e_heat) == (0, 0)


def test_drying_counts_as_cooling():
    raw = base_raw(**{HVAC: [(at(0), "drying")]})
    s = one(raw, roles(rated_kw=2.0))
    assert s.e_cool == pytest.approx(0.5)
    assert s.e_heat == 0


def test_split_between_cooling_and_heating():
    raw = base_raw(
        **{
            POWER: [(at(0), "1200")],
            HVAC: [(at(0), "cooling"), (at(5), "heating"), (at(10), "idle")],
        }
    )
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert s.e_cool == pytest.approx(0.15)
    assert s.e_heat == pytest.approx(0.15)


def test_measured_energy_in_a_partly_idle_step_goes_to_the_active_mode():
    # Fan/idle energy in a step that also cooled is attributed in proportion
    # to the active modes, so here all of it is cooling.
    raw = base_raw(**{POWER: [(at(0), "1000")], HVAC: [(at(0), "cooling"), (at(7.5), "fan")]})
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert s.e_cool == pytest.approx(0.25)
    assert s.e_heat == 0


@pytest.mark.parametrize("action", ["idle", "off", "fan", "unavailable", "garbage"])
def test_measured_energy_with_no_cooling_or_heating_is_dropped(action):
    raw = base_raw(**{POWER: [(at(0), "1000")], HVAC: [(at(0), action)]})
    s = one(raw, roles(power=POWER, power_kind="W"))
    assert (s.e_cool, s.e_heat) == (0, 0)


def test_hvac_action_missing_from_raw_gives_zero_energy():
    raw = base_raw(**{POWER: [(at(0), "1000")]})
    s = one(raw, roles(power=POWER, power_kind="W", rated_kw=3.0))
    assert (s.e_cool, s.e_heat) == (0, 0)


def test_power_sensor_garbage_beyond_fill_uses_rated_fallback():
    raw = base_raw(
        **{POWER: [(at(0), "1000"), (at(1), "garbage")], HVAC: [(at(0), "cooling")]}
    )
    r = roles(power=POWER, power_kind="W", rated_kw=2.0)
    by_t = {s.t: s.e_cool for s in run(raw, r, minutes=60)}
    assert by_t[at(0)] == pytest.approx(0.25)  # filled through 00:31
    assert by_t[at(30)] == pytest.approx(0.5)  # 1 min covered: rated fallback


# --- Dehumidifier energy ---


def test_dehum_power_is_integrated_as_watts():
    raw = base_raw(**{DEHUM_POWER: [(at(0), "500")]})
    assert one(raw, roles(dehum_power=DEHUM_POWER)).e_dehum == pytest.approx(0.125)


def test_dehum_power_gap_contributes_nothing():
    raw = base_raw(**{DEHUM_POWER: [(at(5), "600")]})
    assert one(raw, roles(dehum_power=DEHUM_POWER)).e_dehum == pytest.approx(0.1)


def test_dehum_power_fill_and_partial_coverage_without_state_config():
    raw = base_raw(**{DEHUM_POWER: [(at(0), "600"), (at(5), "unavailable")]})
    by_t = {s.t: s.e_dehum for s in run(raw, roles(dehum_power=DEHUM_POWER), minutes=45)}
    assert by_t[at(0)] == pytest.approx(0.15)  # 600 W, filled from 00:05
    assert by_t[at(15)] == pytest.approx(0.15)
    assert by_t[at(30)] == pytest.approx(0.6 * 5 / 60)  # fill ends 00:35, no fallback


def test_dehum_power_under_half_the_step_uses_rated_fallback():
    raw = base_raw(**{DEHUM_POWER: [(at(14), "300")], DEHUM_STATE: [(at(0), "on")]})
    r = roles(dehum_power=DEHUM_POWER, dehum_state=DEHUM_STATE, dehum_rated_w=500.0)
    assert one(raw, r).e_dehum == pytest.approx(0.125)


def test_dehum_power_at_least_half_the_step_is_integrated_despite_state_config():
    raw = base_raw(**{DEHUM_POWER: [(at(7.5), "300")], DEHUM_STATE: [(at(0), "on")]})
    r = roles(dehum_power=DEHUM_POWER, dehum_state=DEHUM_STATE, dehum_rated_w=500.0)
    assert one(raw, r).e_dehum == pytest.approx(0.3 * 7.5 / 60)


def test_dehum_state_with_rated_watts():
    raw = base_raw(**{DEHUM_STATE: [(at(0), "off"), (at(7.5), "on")]})
    r = roles(dehum_state=DEHUM_STATE, dehum_rated_w=600.0)
    assert one(raw, r).e_dehum == pytest.approx(0.075)


def test_dehum_power_takes_priority_over_state():
    raw = base_raw(**{DEHUM_POWER: [(at(0), "500")], DEHUM_STATE: [(at(0), "on")]})
    r = roles(dehum_power=DEHUM_POWER, dehum_state=DEHUM_STATE, dehum_rated_w=1000.0)
    assert one(raw, r).e_dehum == pytest.approx(0.125)


def test_dehum_energy_zero_without_config():
    raw = base_raw(**{DEHUM_STATE: [(at(0), "on")]})
    assert one(raw).e_dehum == 0
    assert one(raw, roles(dehum_state=DEHUM_STATE)).e_dehum == 0


# --- Occupancy ---


def test_occupancy_none_when_unconfigured():
    assert one(base_raw()).occupied is None


def test_occupancy_true_if_on_at_any_time_in_the_step():
    raw = base_raw(**{OCC: [(at(0), "off"), (at(14), "on"), (at(14.5), "off")]})
    assert one(raw, roles(occupancy=[OCC])).occupied is True


def test_occupancy_false_when_configured_and_never_on():
    raw = base_raw(**{OCC: [(at(0), "off")], OCC_2: [(at(0), "unavailable")]})
    assert one(raw, roles(occupancy=[OCC, OCC_2])).occupied is False
    assert one(base_raw(), roles(occupancy=[OCC])).occupied is False


def test_occupancy_any_key():
    raw = base_raw(**{OCC: [(at(0), "off")], OCC_2: [(at(-60), "on")]})
    assert one(raw, roles(occupancy=[OCC, OCC_2])).occupied is True


def test_occupancy_on_at_step_end_belongs_to_the_next_step():
    raw = base_raw(**{OCC: [(at(0), "off"), (at(15), "on")]})
    samples = run(raw, roles(occupancy=[OCC]), minutes=30)
    assert [s.occupied for s in samples] == [False, True]


# --- Time handling ---


def test_steps_must_fit_entirely_before_end():
    assert [s.t for s in run(base_raw(), minutes=40)] == [at(0), at(15)]


def test_end_equal_to_start_gives_empty_list():
    assert run(base_raw(), minutes=0) == []


def test_t_is_the_step_start_in_utc():
    zone = timezone(timedelta(hours=-5))
    start = datetime(2026, 6, 30, 19, 0, tzinfo=zone)  # == T0
    samples = run(base_raw(), start=start, minutes=30)
    assert [s.t for s in samples] == [at(0), at(15)]
    assert all(s.t.tzinfo is UTC for s in samples)


def test_dst_fall_back_day_steps_in_real_time():
    tz = ZoneInfo("America/New_York")
    start = datetime(2026, 11, 1, tzinfo=tz)
    end = datetime(2026, 11, 2, tzinfo=tz)
    raw = {T_IN: [(start, "70")], T_OUT: [(start, "50")]}
    samples = resample(raw, roles(), start, end)
    assert len(samples) == 25 * 4
    assert all(b.t - a.t == STEP for a, b in zip(samples, samples[1:], strict=False))


def test_dst_spring_forward_day_steps_in_real_time():
    tz = ZoneInfo("America/New_York")
    start = datetime(2026, 3, 8, tzinfo=tz)
    end = datetime(2026, 3, 9, tzinfo=tz)
    raw = {T_IN: [(start, "70")], T_OUT: [(start, "50")]}
    assert len(resample(raw, roles(), start, end)) == 23 * 4


def test_window_across_the_fall_back_fold_is_measured_in_real_time():
    tz = ZoneInfo("America/New_York")
    # 01:30 EDT (fold=0) is an hour before 01:15 EST (fold=1) in real time,
    # though its wall-clock time is later.
    start = datetime(2026, 11, 1, 1, 30, tzinfo=tz, fold=0)
    end = datetime(2026, 11, 1, 1, 15, tzinfo=tz, fold=1)
    raw = {T_IN: [(start, "70")], T_OUT: [(start, "50")]}
    assert len(resample(raw, roles(), start, end)) == 3


def test_custom_step():
    samples = resample(base_raw(), roles(), T0, at(60), timedelta(minutes=30))
    assert [s.t for s in samples] == [at(0), at(30)]


def test_raw_times_in_other_zones_are_compared_as_instants():
    zone = timezone(timedelta(hours=2))
    raw = base_raw()
    raw[T_IN] = [(datetime(2026, 7, 1, 2, 0, tzinfo=zone), "70"), (at(5).astimezone(zone), "74")]
    assert one(raw).t_in == pytest.approx((70 * 5 + 74 * 10) / 15)


# --- Argument validation ---


def test_naive_start_or_end_raises():
    naive = datetime(2026, 7, 1)
    with pytest.raises(ValueError, match="start"):
        resample(base_raw(), roles(), naive, at(15))
    with pytest.raises(ValueError, match="end"):
        resample(base_raw(), roles(), T0, naive + STEP)


def test_end_before_start_raises():
    with pytest.raises(ValueError, match="end"):
        resample(base_raw(), roles(), at(15), T0)


@pytest.mark.parametrize("step", [timedelta(0), timedelta(minutes=-15), 900])
def test_bad_step_raises(step):
    with pytest.raises(ValueError, match="step"):
        resample(base_raw(), roles(), T0, at(15), step)


def test_bad_unit_raises():
    with pytest.raises(ValueError, match="unit"):
        run(base_raw(), roles(unit="K"))


@pytest.mark.parametrize("kind", [None, "J", "w"])
def test_power_without_valid_kind_raises(kind):
    with pytest.raises(ValueError, match="power_kind"):
        run(base_raw(), roles(power=POWER, power_kind=kind))


@pytest.mark.parametrize(
    ("field", "value", "shown"),
    [
        ("rated_kw", -1.0, "-1"),
        ("rated_kw", math.nan, "nan"),
        ("rated_kw", math.inf, "inf"),
        ("rated_kw", True, "bool"),
        ("rated_kw", "3", "str"),
        ("dehum_rated_w", -500, "-500"),
        ("dehum_rated_w", math.nan, "nan"),
    ],
)
def test_bad_ratings_raise(field, value, shown):
    with pytest.raises(ValueError, match=field) as err:
        run(base_raw(), roles(**{field: value}))
    assert shown in str(err.value)
    assert "'" not in str(err.value)


def test_empty_t_in_raises():
    with pytest.raises(ValueError, match="t_in"):
        run(base_raw(), roles(t_in=[]))


@pytest.mark.parametrize("field", ["t_in", "rh_in", "occupancy"])
def test_single_string_instead_of_a_key_list_raises(field):
    with pytest.raises(ValueError, match=field):
        run(base_raw(), roles(**{field: T_IN}))


@pytest.mark.parametrize("field", ["t_out", "hvac_action"])
def test_non_string_required_key_raises(field):
    with pytest.raises(ValueError, match=field):
        run(base_raw(), roles(**{field: None}))


def test_none_required_key_message_says_none():
    with pytest.raises(ValueError) as err:
        run(base_raw(), roles(t_out=None))
    assert str(err.value) == "t_out must be a sensor key, got None"


def test_tuple_key_lists_are_accepted():
    raw = base_raw(**{T_IN_2: [(at(0), "74")]})
    assert one(raw, roles(t_in=(T_IN, T_IN_2))).t_in == 73


def test_decimal_ratings_are_accepted():
    raw = base_raw(**{HVAC: [(at(0), "cooling")], DEHUM_STATE: [(at(0), "on")]})
    r = roles(rated_kw=Decimal("2"), dehum_state=DEHUM_STATE, dehum_rated_w=Decimal("400"))
    s = one(raw, r)
    assert s.e_cool == pytest.approx(0.5)
    assert s.e_dehum == pytest.approx(0.1)


@pytest.mark.parametrize("field", ["rated_kw", "dehum_rated_w"])
@pytest.mark.parametrize("value", [10**400, Decimal("1e400")], ids=["int", "decimal"])
def test_ratings_too_large_for_a_float_raise_value_error(field, value):
    with pytest.raises(ValueError, match=f"{field} .*too large for a float"):
        run(base_raw(), roles(**{field: value}))


def test_int_ratings_are_accepted():
    raw = base_raw(**{HVAC: [(at(0), "cooling")]})
    assert one(raw, roles(rated_kw=2)).e_cool == pytest.approx(0.5)


# --- Performance ---


def test_90_days_resample_quickly():
    days = 90
    changes = days * 24 * 12  # one change every 5 minutes
    raw = {
        T_IN: [(at(5 * i), f"{70 + (i % 7) * 0.5}") for i in range(changes)],
        T_IN_2: [(at(5 * i + 2), f"{71 + (i % 5) * 0.5}") for i in range(changes)],
        T_OUT: [(at(5 * i + 1), f"{80 + (i % 11)}") for i in range(changes)],
        RH_OUT: [(at(5 * i + 3), f"{50 + (i % 13)}") for i in range(changes)],
        POWER: [
            (at(5 * i + 4), "unavailable" if i % 50 == 0 else f"{i % 3000}")
            for i in range(changes)
        ],
        HVAC: [(at(5 * i), ("cooling", "idle", "heating")[i % 3]) for i in range(changes)],
    }
    r = roles(t_in=[T_IN, T_IN_2], rh_out=RH_OUT, power=POWER, power_kind="W", rated_kw=3.0)
    began = time.perf_counter()
    samples = resample(raw, r, T0, T0 + timedelta(days=days))
    elapsed = time.perf_counter() - began
    assert len(samples) == days * 96
    assert elapsed < 3.0, f"resample took {elapsed:.2f} s"

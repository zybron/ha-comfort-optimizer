"""Tests for the occupancy tracker and the unoccupied setback limits."""

from __future__ import annotations

import dataclasses
import json
import math
from datetime import UTC, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from custom_components.comfort_optimizer.core.clock import last_wall_exit
from custom_components.comfort_optimizer.core.comfort import (
    defaults_for_unit,
    in_window,
    limits_at,
    temp_delta,
)
from custom_components.comfort_optimizer.core.occupancy import (
    OccupancyTracker,
    setback_limits,
)
from custom_components.comfort_optimizer.core.types import ComfortLimits, ThermalParams
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F

# A fixed-offset "local" zone, so the tests never depend on the machine's zone.
LOCAL = timezone(timedelta(hours=-5))
# A real zone with DST, shared by every datetime as HA's dt_util.now() does.
NY = ZoneInfo("America/New_York")
DAY = datetime(2026, 7, 1, 14, 0, tzinfo=LOCAL)  # 14:00, outside the sleep window
NIGHT = datetime(2026, 7, 2, 2, 0, tzinfo=LOCAL)  # 02:00, inside 23:00-06:00
MIN = timedelta(minutes=1)
S_F = defaults_for_unit(UNIT_F)
RECOVERY = timedelta(minutes=20)  # 20 / 15 = 4/3 model steps


def _sensed(**kwargs) -> OccupancyTracker:
    """A tracker with sensors whose last "on" was at `DAY`."""
    tracker = OccupancyTracker(has_sensors=True, **kwargs)
    assert tracker.update(DAY, True, S_F) is True
    return tracker


# --- OccupancyTracker ---------------------------------------------------------


def test_defaults():
    tracker = OccupancyTracker()
    assert tracker.delay == timedelta(minutes=30)
    assert tracker.bedroom is False
    assert tracker.has_sensors is False
    assert tracker.last_on is None
    assert tracker.occupied is True


def test_without_sensors_always_occupied():
    tracker = OccupancyTracker()
    for minutes in (0, 30, 60, 24 * 60):
        assert tracker.update(DAY + minutes * MIN, False, S_F) is True
        assert tracker.occupied is True
    assert tracker.update(NIGHT, True, S_F) is True
    assert tracker.last_on is None


def test_unoccupied_only_after_30_minutes_all_off():
    tracker = _sensed()
    assert tracker.update(DAY + 10 * MIN, False, S_F) is True
    assert tracker.update(DAY + 29 * MIN, False, S_F) is True
    assert tracker.occupied is True
    assert tracker.update(DAY + 30 * MIN, False, S_F) is False
    assert tracker.occupied is False
    assert tracker.update(DAY + 90 * MIN, False, S_F) is False
    assert tracker.last_on == DAY


def test_last_on_is_stored_in_utc():
    tracker = _sensed()
    assert tracker.last_on == DAY
    assert tracker.last_on.tzinfo is UTC


def test_boundary_just_under_the_delay():
    tracker = _sensed()
    just_under = DAY + 30 * MIN - timedelta(microseconds=1)
    assert tracker.update(just_under, False, S_F) is True
    assert tracker.update(DAY + 30 * MIN, False, S_F) is False


def test_occupied_again_immediately_on_any_on():
    tracker = _sensed()
    assert tracker.update(DAY + 45 * MIN, False, S_F) is False
    back = DAY + 46 * MIN
    assert tracker.update(back, True, S_F) is True
    assert tracker.occupied is True
    assert tracker.last_on == back
    # The delay restarts from the new "on".
    assert tracker.update(back + 29 * MIN, False, S_F) is True
    assert tracker.update(back + 30 * MIN, False, S_F) is False


def test_on_keeps_resetting_the_delay():
    tracker = _sensed()
    assert tracker.update(DAY + 20 * MIN, True, S_F) is True
    # 25 minutes after the last on.
    assert tracker.update(DAY + 45 * MIN, False, S_F) is True
    assert tracker.update(DAY + 50 * MIN, False, S_F) is False


def test_startup_without_on_counts_as_occupied():
    tracker = OccupancyTracker(has_sensors=True)
    assert tracker.update(DAY, False, S_F) is True
    assert tracker.last_on == DAY
    assert tracker.update(DAY + 29 * MIN, False, S_F) is True
    assert tracker.update(DAY + 30 * MIN, False, S_F) is False


def test_custom_delay():
    tracker = _sensed(delay=timedelta(minutes=10))
    assert tracker.update(DAY + 9 * MIN, False, S_F) is True
    assert tracker.update(DAY + 10 * MIN, False, S_F) is False


def test_bedroom_stays_occupied_at_night_with_sensors_off():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    assert tracker.update(NIGHT - 5 * timedelta(hours=1), True, S_F) is True  # 21:00
    assert tracker.update(NIGHT, False, S_F) is True
    assert tracker.occupied is True
    # The sleep window counts as an "on".
    assert tracker.last_on == NIGHT


def test_bedroom_delay_runs_from_sleep_end():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    assert tracker.update(NIGHT - 4 * timedelta(hours=1), True, S_F) is True  # 22:00
    assert tracker.update(NIGHT, False, S_F) is True  # 02:00, in the window
    sleep_end = NIGHT.replace(hour=6)
    # No update between 02:00 and 06:00, yet the delay still runs from 06:00.
    assert tracker.update(sleep_end + 29 * MIN, False, S_F) is True
    assert tracker.last_on == sleep_end
    just_under = sleep_end + 30 * MIN - timedelta(microseconds=1)
    assert tracker.update(just_under, False, S_F) is True
    assert tracker.update(sleep_end + 30 * MIN, False, S_F) is False


def test_bedroom_delay_after_sleep_end_with_regular_updates():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    sleep_end = NIGHT.replace(hour=6)
    for minutes in range(-60, 30, 15):  # every 15 minutes, 05:00 to 06:15
        assert tracker.update(sleep_end + minutes * MIN, False, S_F) is True
    assert tracker.update(sleep_end + 29 * MIN, False, S_F) is True
    assert tracker.update(sleep_end + 30 * MIN, False, S_F) is False
    # A later "on" still works as usual.
    assert tracker.update(sleep_end + 40 * MIN, True, S_F) is True


def test_bedroom_with_empty_sleep_window_follows_sensors():
    s = dataclasses.replace(S_F, sleep_start=time(6, 0), sleep_end=time(6, 0))
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    assert tracker.update(NIGHT, True, s) is True
    assert tracker.update(NIGHT.replace(hour=6, minute=10), False, s) is False


def test_bedroom_outside_sleep_window_follows_sensors():
    tracker = _sensed(bedroom=True)
    assert tracker.update(DAY + 30 * MIN, False, S_F) is False


def test_non_bedroom_at_night_follows_sensors():
    tracker = OccupancyTracker(has_sensors=True)
    assert tracker.update(NIGHT - timedelta(hours=1), True, S_F) is True
    assert tracker.update(NIGHT, False, S_F) is False


def test_bedroom_sleep_window_crosses_midnight():
    s = dataclasses.replace(S_F, sleep_start=time(22, 0), sleep_end=time(7, 0))
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    evening = datetime(2026, 7, 1, 21, 0, tzinfo=LOCAL)
    assert tracker.update(evening, True, s) is True
    # Long after the last on, on both sides of midnight: held occupied.
    assert tracker.update(evening.replace(hour=22), False, s) is True
    assert tracker.update(evening.replace(hour=23, minute=59), False, s) is True
    morning = datetime(2026, 7, 2, 0, 0, tzinfo=LOCAL)
    assert tracker.update(morning, False, s) is True
    assert tracker.update(morning.replace(hour=6, minute=59), False, s) is True
    # The window ends at 07:00; the 30-minute delay runs from there.
    assert tracker.update(morning.replace(hour=7), False, s) is True
    assert tracker.update(morning.replace(hour=7, minute=29), False, s) is True
    assert tracker.update(morning.replace(hour=7, minute=30), False, s) is False
    # Just before the next window starts, still unoccupied.
    assert tracker.update(morning.replace(hour=21, minute=59), False, s) is False
    assert tracker.update(morning.replace(hour=22), False, s) is True


def test_bedroom_window_uses_now_local_wall_clock():
    """The sleep window is read from `now_local`'s own wall clock."""
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    assert tracker.update(NIGHT - timedelta(hours=3), True, S_F) is True
    # The same instant as NIGHT (02:00 local) reads 07:00 in UTC, which is
    # outside the sleep window.
    assert tracker.update(NIGHT.astimezone(UTC), False, S_F) is False
    assert tracker.update(NIGHT, False, S_F) is True


def test_clock_moving_backwards_is_occupied_and_recovers():
    tracker = _sensed()
    earlier = DAY - timedelta(hours=2)
    # A last "on" in the future of `now` is pulled back to `now`.
    assert tracker.update(earlier, False, S_F) is True
    assert tracker.last_on == earlier
    assert tracker.update(earlier + 30 * MIN, False, S_F) is False


def test_last_on_comparison_works_across_time_zones():
    tracker = _sensed()
    utc_now = (DAY + 30 * MIN).astimezone(UTC)
    assert tracker.update(utc_now, False, S_F) is False


@pytest.mark.parametrize(
    "now",
    [datetime(2026, 7, 1, 14, 0), "2026-07-01T14:00:00-05:00", None, 0],
)
def test_update_rejects_bad_now(now):
    tracker = OccupancyTracker(has_sensors=True)
    with pytest.raises(ValueError, match="now_local must be a datetime with a time"):
        tracker.update(now, False, S_F)


@pytest.mark.parametrize("any_on", [1, 0, None, "on", 1.0])
def test_update_rejects_non_bool_any_on(any_on):
    tracker = OccupancyTracker(has_sensors=True)
    with pytest.raises(ValueError, match="any_on must be True or False"):
        tracker.update(DAY, any_on, S_F)


def test_update_accepts_numpy_bool():
    np = pytest.importorskip("numpy")
    tracker = _sensed()
    assert tracker.update(DAY + 45 * MIN, np.False_, S_F) is False
    assert tracker.update(DAY + 50 * MIN, np.True_, S_F) is True
    assert tracker.last_on == DAY + 50 * MIN


def test_update_rejects_now_utc_cannot_express():
    tracker = OccupancyTracker(has_sensors=True)
    now = datetime(1, 1, 1, tzinfo=timezone(timedelta(hours=14)))
    with pytest.raises(ValueError, match="now_local is out of range for UTC"):
        tracker.update(now, False, S_F)


@pytest.mark.parametrize(
    ("delay", "shown"),
    [
        (timedelta(0), "0:00:00"),
        (timedelta(minutes=-5), "-1 day, 23:55:00"),
        (30, "30"),
        (None, "None"),
        ("30 min", "a value of type str"),
    ],
)
def test_rejects_bad_delay(delay, shown):
    with pytest.raises(ValueError) as info:
        OccupancyTracker(delay=delay)
    assert str(info.value) == f"delay must be a positive timedelta, got {shown}"


@pytest.mark.parametrize("name", ["bedroom", "has_sensors"])
@pytest.mark.parametrize("value", [1, "yes", None])
def test_rejects_non_bool_flags(name, value):
    with pytest.raises(ValueError, match=f"{name} must be True or False"):
        OccupancyTracker(**{name: value})


def test_to_dict_round_trip():
    tracker = _sensed(delay=timedelta(minutes=10), bedroom=True)
    assert tracker.update(DAY + 15 * MIN, False, S_F) is False
    data = tracker.to_dict()
    assert data == {"last_on": "2026-07-01T19:00:00+00:00", "occupied": False}
    # JSON-safe, as HA's storage needs.
    data = json.loads(json.dumps(data))

    restored = OccupancyTracker.from_dict(
        data, delay=timedelta(minutes=10), bedroom=True, has_sensors=True
    )
    assert restored.last_on == DAY
    assert restored.last_on.tzinfo is UTC
    assert restored.occupied is False
    assert restored.delay == timedelta(minutes=10)
    assert restored.bedroom is True
    assert restored.has_sensors is True
    assert restored.to_dict() == tracker.to_dict()


def test_restored_tracker_continues_the_delay():
    tracker = _sensed()
    assert tracker.update(DAY + 5 * MIN, False, S_F) is True
    restored = OccupancyTracker.from_dict(tracker.to_dict(), has_sensors=True)
    # The restart did not reset the delay: still measured from DAY.
    assert restored.update(DAY + 29 * MIN, False, S_F) is True
    assert restored.update(DAY + 30 * MIN, False, S_F) is False


def test_fresh_to_dict():
    assert OccupancyTracker().to_dict() == {"last_on": None, "occupied": True}


def test_from_dict_defaults():
    data = {"last_on": DAY.isoformat(), "occupied": True}
    restored = OccupancyTracker.from_dict(data)
    assert restored.delay == timedelta(minutes=30)
    assert restored.bedroom is False
    assert restored.has_sensors is False
    assert restored.last_on == DAY
    assert restored.last_on.tzinfo is UTC


@pytest.mark.parametrize(
    "data",
    [
        None,
        "garbage",
        42,
        [DAY.isoformat(), False],
        {},
        {"occupied": False},  # no last_on
        {"last_on": None, "occupied": False},
        {"last_on": "not a time", "occupied": False},
        {"last_on": "", "occupied": False},
        {"last_on": "2026-07-01T14:00:00", "occupied": False},  # naive
        {"last_on": 1751396400, "occupied": False},  # wrong type
        {"last_on": DAY, "occupied": False},  # a datetime, not a string
        {"last_on": DAY.isoformat()},  # no occupied
        {"last_on": DAY.isoformat(), "occupied": "false"},
        {"last_on": DAY.isoformat(), "occupied": 0},
        {"last_on": DAY.isoformat(), "occupied": None},
        # Valid ISO, but UTC cannot express it (astimezone overflows).
        {"last_on": "0001-01-01T00:00:00+14:00", "occupied": False},
        {"last_on": "9999-12-31T23:59:59-14:00", "occupied": False},
    ],
)
def test_from_dict_malformed_gives_fresh_state(data):
    restored = OccupancyTracker.from_dict(data, has_sensors=True)
    assert restored.last_on is None
    assert restored.occupied is True
    assert restored.has_sensors is True
    # And it then behaves like a tracker at startup.
    assert restored.update(DAY, False, S_F) is True
    assert restored.last_on == DAY


def test_from_dict_still_validates_configuration():
    with pytest.raises(ValueError, match="delay must be a positive timedelta"):
        OccupancyTracker.from_dict({}, delay=timedelta(0))


# --- DST: elapsed time, not wall-clock time ------------------------------------

# 2026-03-08 02:00 EST -> 03:00 EDT; 2026-11-01 02:00 EDT -> 01:00 EST.
SPRING_ON = datetime(2026, 3, 8, 1, 55, tzinfo=NY)  # EST, 06:55 UTC
FALL_ON = datetime(2026, 11, 1, 0, 55, tzinfo=NY)  # EDT, 04:55 UTC


def _trackers(on: datetime, **kwargs) -> list[OccupancyTracker]:
    """A live tracker whose last "on" was `on`, and the same one restored."""
    live = OccupancyTracker(has_sensors=True, **kwargs)
    assert live.update(on, True, S_F) is True
    restored = OccupancyTracker.from_dict(live.to_dict(), has_sensors=True, **kwargs)
    return [live, restored]


@pytest.mark.parametrize("which", [0, 1], ids=["live", "restored"])
def test_spring_forward_measures_elapsed_time(which):
    tracker = _trackers(SPRING_ON)[which]
    # 03:05 EDT is 10 real minutes after 01:55 EST (70 on the wall clock).
    assert tracker.update(datetime(2026, 3, 8, 3, 5, tzinfo=NY), False, S_F) is True
    assert tracker.update(datetime(2026, 3, 8, 3, 24, tzinfo=NY), False, S_F) is True
    assert tracker.update(datetime(2026, 3, 8, 3, 25, tzinfo=NY), False, S_F) is False


@pytest.mark.parametrize("which", [0, 1], ids=["live", "restored"])
def test_fall_back_measures_elapsed_time(which):
    tracker = _trackers(FALL_ON)[which]
    first = datetime(2026, 11, 1, 1, 20, tzinfo=NY)  # EDT, 25 real minutes
    assert tracker.update(first, False, S_F) is True
    assert tracker.update(first.replace(minute=24), False, S_F) is True
    assert tracker.update(first.replace(minute=25), False, S_F) is False
    # 01:20 EST (the repeated hour) is 85 real minutes after 00:55 EDT,
    # although its wall clock reads only 25 minutes later.
    assert tracker.update(first.replace(fold=1), False, S_F) is False


@pytest.mark.parametrize("which", [0, 1], ids=["live", "restored"])
def test_fall_back_is_not_mistaken_for_the_clock_going_backwards(which):
    on = datetime(2026, 11, 1, 1, 50, tzinfo=NY)  # EDT, 05:50 UTC
    tracker = _trackers(on)[which]
    # 01:10 EST reads earlier on the wall clock but is 20 real minutes later.
    later = datetime(2026, 11, 1, 1, 10, fold=1, tzinfo=NY)
    assert tracker.update(later, False, S_F) is True
    assert tracker.last_on == datetime(2026, 11, 1, 5, 50, tzinfo=UTC)
    # 01:20 EST is 30 real minutes after the on.
    assert tracker.update(later.replace(minute=20), False, S_F) is False


def test_live_and_restored_trackers_agree_across_dst():
    for on in (SPRING_ON, FALL_ON):
        live, restored = _trackers(on)
        for minutes in range(0, 120, 5):
            now = (on.astimezone(UTC) + minutes * MIN).astimezone(NY)
            assert live.update(now, False, S_F) == restored.update(now, False, S_F)
            assert live.update(now, False, S_F) == (minutes < 30)


def test_bedroom_repeated_fall_back_hour_is_inside_the_sleep_window():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    on = datetime(2026, 10, 31, 23, 30, tzinfo=NY)  # EDT
    assert tracker.update(on, True, S_F) is True
    first = datetime(2026, 11, 1, 1, 30, tzinfo=NY)  # EDT, 05:30 UTC
    second = first.replace(fold=1)  # EST, 06:30 UTC
    assert tracker.update(first, False, S_F) is True
    assert tracker.update(second, False, S_F) is True
    assert tracker.last_on == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    # Sleep ends at 06:00 EST (11:00 UTC); the delay runs from there.
    sleep_end = datetime(2026, 11, 1, 6, 0, tzinfo=NY)
    assert tracker.update(sleep_end + 29 * MIN, False, S_F) is True
    assert tracker.last_on == datetime(2026, 11, 1, 11, 0, tzinfo=UTC)
    assert tracker.update(sleep_end + 30 * MIN, False, S_F) is False


def test_bedroom_sleep_end_on_spring_forward_day():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    assert tracker.update(SPRING_ON, False, S_F) is True  # in the window
    # 06:00 EDT is 10:00 UTC.
    sleep_end = datetime(2026, 3, 8, 6, 0, tzinfo=NY)
    assert tracker.update(sleep_end + 29 * MIN, False, S_F) is True
    assert tracker.last_on == datetime(2026, 3, 8, 10, 0, tzinfo=UTC)
    assert tracker.update(sleep_end + 30 * MIN, False, S_F) is False


# --- Window end on DST days: credited at the real exit, never later ---------

# 23:00-02:30: on 2026-03-08 the wall clock jumps from 02:00 EST to 03:00
# EDT, so 02:30 never happens and the window really ends at 03:00 EDT
# (07:00 UTC).
GAP_SETTINGS = dataclasses.replace(S_F, sleep_start=time(23, 0), sleep_end=time(2, 30))
# 23:00-01:30: on 2026-11-01, 01:00-02:00 happens twice. The window is left at
# 01:30 EDT (05:30 UTC), re-entered at 01:00 EST (06:00 UTC) and finally
# left at 01:30 EST (06:30 UTC).
FOLD_SETTINGS = dataclasses.replace(S_F, sleep_start=time(23, 0), sleep_end=time(1, 30))


def _run_every(minutes: int, start_utc: datetime, end_utc: datetime, s) -> list:
    """(UTC time, occupied) for a bedroom zone, sensors off, every `minutes`."""
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    results = []
    now = start_utc
    while now <= end_utc:
        results.append((now, tracker.update(now.astimezone(NY), False, s)))
        now += minutes * MIN
    return results


@pytest.mark.parametrize("minutes", [1, 5, 15])
def test_sleep_end_in_spring_forward_gap_has_no_flap(minutes):
    start = datetime(2026, 3, 8, 4, 0, tzinfo=UTC)  # 23:00 EST, Mar 7
    end = datetime(2026, 3, 8, 10, 0, tzinfo=UTC)  # 06:00 EDT
    real_exit = datetime(2026, 3, 8, 7, 0, tzinfo=UTC)  # 03:00 EDT
    for now, occupied in _run_every(minutes, start, end, GAP_SETTINGS):
        assert occupied is (now < real_exit + 30 * MIN), now.astimezone(NY)


def test_sleep_end_in_spring_forward_gap_credits_the_transition():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    on = datetime(2026, 3, 8, 1, 55, tzinfo=NY)  # EST, in the window
    assert tracker.update(on, False, GAP_SETTINGS) is True
    exit_utc = datetime(2026, 3, 8, 7, 0, tzinfo=UTC)  # 03:00 EDT
    after = datetime(2026, 3, 8, 3, 25, tzinfo=NY)  # EDT, 25 min after the exit
    assert tracker.update(after, False, GAP_SETTINGS) is True
    assert tracker.last_on == exit_utc
    assert tracker.update(after.replace(minute=30), False, GAP_SETTINGS) is False
    # A stale end (02:30 read as EST, 07:30 UTC) must never be credited.
    for minute in (31, 45, 59):
        now = after.replace(minute=minute)
        assert tracker.update(now, False, GAP_SETTINGS) is False
        assert tracker.last_on == exit_utc


@pytest.mark.parametrize("minutes", [1, 5, 15])
def test_sleep_end_in_repeated_hour_ends_grace_after_second_occurrence(minutes):
    start = datetime(2026, 11, 1, 3, 0, tzinfo=UTC)  # 23:00 EDT, Oct 31
    end = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)  # 04:00 EST
    second_exit = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)  # 01:30 EST
    for now, occupied in _run_every(minutes, start, end, FOLD_SETTINGS):
        assert occupied is (now < second_exit + 30 * MIN), now.astimezone(NY)


def test_sleep_end_in_repeated_hour_credits_the_latest_past_occurrence():
    tracker = OccupancyTracker(has_sensors=True, bedroom=True)
    on = datetime(2026, 11, 1, 1, 0, tzinfo=NY)  # EDT, in the window
    assert tracker.update(on, False, FOLD_SETTINGS) is True
    # 01:45 EDT: only the first 01:30 (05:30 UTC) has passed.
    first_gap = datetime(2026, 11, 1, 1, 45, tzinfo=NY)
    assert tracker.update(first_gap, False, FOLD_SETTINGS) is True
    assert tracker.last_on == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    # 01:45 EST: the second 01:30 (06:30 UTC) is the latest exit.
    second_gap = first_gap.replace(fold=1)
    assert tracker.update(second_gap, False, FOLD_SETTINGS) is True
    assert tracker.last_on == datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
    final = datetime(2026, 11, 1, 7, 0, tzinfo=UTC)  # second 01:30 + 30 min
    assert tracker.update(final, False, FOLD_SETTINGS) is False


def test_sleep_end_credit_on_ordinary_days_is_unchanged():
    # The same 23:00-02:30 window a week later, without a DST change.
    start = datetime(2026, 3, 15, 3, 0, tzinfo=UTC)  # 23:00 EDT, Mar 14
    end = datetime(2026, 3, 15, 9, 0, tzinfo=UTC)
    real_exit = datetime(2026, 3, 15, 6, 30, tzinfo=UTC)  # 02:30 EDT
    for minutes in (5, 15):
        for now, occupied in _run_every(minutes, start, end, GAP_SETTINGS):
            assert occupied is (now < real_exit + 30 * MIN), now.astimezone(NY)


# 23:00-01:00: on 2026-11-01, 01:00 is the first wall time of the repeated
# hour. The window is left at 01:00 EDT (05:00 UTC); at 06:00 UTC the clock
# jumps back from 01:59:59 EDT to 01:00 EST, which is not a new exit.
LANDING_SETTINGS = dataclasses.replace(
    S_F, sleep_start=time(23, 0), sleep_end=time(1, 0)
)


@pytest.mark.parametrize("minutes", [1, 5, 15])
def test_sleep_end_at_fall_back_landing_time_is_not_re_credited(minutes):
    start = datetime(2026, 11, 1, 3, 0, tzinfo=UTC)  # 23:00 EDT, Oct 31
    end = datetime(2026, 11, 1, 9, 0, tzinfo=UTC)  # 04:00 EST
    real_exit = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)  # 01:00 EDT
    for now, occupied in _run_every(minutes, start, end, LANDING_SETTINGS):
        assert occupied is (now < real_exit + 30 * MIN), now.astimezone(NY)


def test_last_end_at_fall_back_landing_time_stays_at_the_first_occurrence():
    first = datetime(2026, 11, 1, 5, 0, tzinfo=UTC)  # 01:00 EDT
    for now in (
        datetime(2026, 11, 1, 5, 30, tzinfo=UTC),  # 01:30 EDT
        datetime(2026, 11, 1, 6, 0, tzinfo=UTC),  # 01:00 EST, the jump back
        datetime(2026, 11, 1, 6, 15, tzinfo=UTC),  # 01:15 EST
        datetime(2026, 11, 1, 8, 0, tzinfo=UTC),  # 03:00 EST
    ):
        assert last_wall_exit(now.astimezone(NY), time(1, 0), now) == first


# (zone, sleep_start, sleep_end): repeated-hour landing times, ends inside a
# repeated hour, a half-hour DST shift (Lord Howe), and ends inside a skipped
# hour. Zones whose rules change between tzdata releases (such as Havana)
# are left out, so the test does not depend on the installed release.
_EXIT_CASES = [
    ("America/New_York", time(23, 0), time(1, 0)),
    ("America/New_York", time(0, 30), time(1, 0)),
    ("America/New_York", time(23, 0), time(1, 30)),
    ("America/New_York", time(23, 0), time(2, 30)),
    ("Europe/Berlin", time(23, 0), time(2, 0)),
    ("Europe/Berlin", time(23, 0), time(2, 30)),
    ("Australia/Lord_Howe", time(23, 0), time(1, 30)),
    ("Australia/Lord_Howe", time(23, 0), time(2, 15)),
]


def _transitions_2026(zone: ZoneInfo) -> list[datetime]:
    """UTC hours in 2026 at which `zone`'s offset changes (to the hour)."""
    found = []
    t = datetime(2026, 1, 1, tzinfo=UTC)
    offset = t.astimezone(zone).utcoffset()
    while t.year == 2026:
        t += timedelta(hours=1)
        now_offset = t.astimezone(zone).utcoffset()
        if now_offset != offset:
            found.append(t)
            offset = now_offset
    return found


@pytest.mark.parametrize(("key", "start", "end"), _EXIT_CASES)
def test_last_end_matches_in_window_exits_minute_by_minute(key, start, end):
    """Brute force: the credited end is always the latest real True->False
    transition of `in_window`, around both of the year's DST transitions."""
    zone = ZoneInfo(key)
    transitions = _transitions_2026(zone)
    assert len(transitions) == 2
    for transition in transitions:
        exits = []
        before = None
        t = transition - timedelta(hours=8)
        while t <= transition + timedelta(hours=8):
            local = t.astimezone(zone)
            inside = in_window(local, start, end)
            if before and not inside:
                exits.append(t)
            before = inside
            if exits:
                assert last_wall_exit(local, end, t) == exits[-1], local
            t += MIN
        assert exits, "the window should be left near the transition"


# --- setback_limits -----------------------------------------------------------

# Default F limits: normal 70-78 (awake), unoccupied 64-82.
NORMAL_F = limits_at(S_F, DAY)
UNOCC_F = limits_at(S_F, DAY, occupied=False)


def _params(
    *,
    a: float = 0.02,
    g: float = 0.05,
    c_cool: float = -1.5,
    c_heat: float = 2.0,
    max_cool_kwh: float = 2.5,
    max_heat_kwh: float = 4.0,
    low_confidence: bool = False,
) -> ThermalParams:
    return ThermalParams(
        a=a,
        g=g,
        c_cool=c_cool,
        c_heat=c_heat,
        max_cool_kwh=max_cool_kwh,
        max_heat_kwh=max_heat_kwh,
        rmse=0.3,
        n_samples=1000,
        low_confidence=low_confidence,
        fitted_at=datetime(2026, 7, 1, tzinfo=UTC),
    )


def test_test_limits_are_the_documented_defaults():
    assert (NORMAL_F.min_temp, NORMAL_F.max_temp) == (70, 78)
    assert (UNOCC_F.min_temp, UNOCC_F.max_temp) == (64, 82)


@pytest.mark.parametrize("p", [None, _params(low_confidence=True)])
def test_low_confidence_or_no_model_widens_by_two_degrees(p):
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
    # 78 + 2 = 80, not the unoccupied 82; 70 - 2 = 68, not 64.
    assert limits == ComfortLimits(68.0, 80.0, UNOCC_F.humidity_goal)


def test_humidity_goal_is_the_unoccupied_goal():
    unocc = dataclasses.replace(UNOCC_F, humidity_goal=63.0)
    for p in (None, _params()):
        limits = setback_limits(NORMAL_F, unocc, p, 90.0, RECOVERY, UNIT_F)
        assert limits.humidity_goal == 63.0


def test_strong_cooling_allows_the_unoccupied_max():
    # Pull-down per step at 78: 1.5 * 2.5 = 3.75; outdoor + gain push:
    # 0.02 * (90 - 78) + 0.05 = 0.29. Drift = 4/3 * (3.75 - 0.29) = 4.61,
    # so 78 + 4.61 = 82.61, capped at 82.
    limits = setback_limits(NORMAL_F, UNOCC_F, _params(), 90.0, RECOVERY, UNIT_F)
    assert limits.max_temp == 82.0


def test_weak_cooling_on_a_hot_afternoon_allows_less_than_80():
    p = _params(c_cool=-0.5, max_cool_kwh=1.5)
    # Pull-down 0.5 * 1.5 = 0.75; push 0.02 * (95 - 78) + 0.05 = 0.39.
    # Drift = 4/3 * (0.75 - 0.39) = 0.48, so 78.48: below 80, above 78.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 95.0, RECOVERY, UNIT_F)
    assert limits.max_temp == pytest.approx(78.48)
    assert NORMAL_F.max_temp < limits.max_temp < 80.0


def test_cooling_overwhelmed_never_goes_below_normal_max():
    p = _params(c_cool=-0.3, max_cool_kwh=1.5)
    # Pull-down 0.3 * 1.5 = 0.45; push 0.02 * (100 - 78) + 0.05 = 0.49.
    # 0.45 - 0.49 < 0, so the drift is floored at 0: max stays 78.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 100.0, RECOVERY, UNIT_F)
    assert limits.max_temp == NORMAL_F.max_temp


def test_cooling_push_ignores_a_cool_outdoors():
    p = _params(c_cool=-0.5, max_cool_kwh=1.5, g=0.05)
    # At 50 outdoors: 0.02 * (50 - 78) + 0.05 = -0.51, floored at 0 (the
    # recovery cannot count on outdoor cooling). Drift = 4/3 * 0.75 = 1.0.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 50.0, RECOVERY, UNIT_F)
    assert limits.max_temp == pytest.approx(79.0)


def test_steps_are_fractional():
    p = _params(c_cool=-0.5, max_cool_kwh=1.5)
    # Push 0.02 * (90 - 78) + 0.05 = 0.29; net 0.75 - 0.29 = 0.46 per step.
    for minutes, steps in ((20, 4 / 3), (15, 1.0), (10, 2 / 3), (30, 2.0)):
        limits = setback_limits(
            NORMAL_F, UNOCC_F, p, 90.0, timedelta(minutes=minutes), UNIT_F
        )
        assert limits.max_temp == pytest.approx(78.0 + steps * 0.46)


def test_strong_heating_allows_the_unoccupied_min():
    # Heat per step at 70: 2.0 * 4.0 = 8.0; loss 0.02 * (70 - 20) - 0.05 = 0.95.
    # Drift = 4/3 * (8.0 - 0.95) = 9.4, so 70 - 9.4 = 60.6, capped at 64.
    limits = setback_limits(NORMAL_F, UNOCC_F, _params(), 20.0, RECOVERY, UNIT_F)
    assert limits.min_temp == 64.0


def test_weak_heating_on_a_cold_night_allows_less_than_two_degrees():
    p = _params(c_heat=0.9, max_heat_kwh=1.5)
    # Heat 0.9 * 1.5 = 1.35; loss 0.02 * (70 - 20) - 0.05 = 0.95.
    # Drift = 4/3 * (1.35 - 0.95) = 0.5333, so 69.467: above 68, below 70.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 20.0, RECOVERY, UNIT_F)
    assert limits.min_temp == pytest.approx(70.0 - 0.4 * 4 / 3)
    assert 68.0 < limits.min_temp < NORMAL_F.min_temp


def test_heating_overwhelmed_never_goes_above_normal_min():
    p = _params(c_heat=0.5, max_heat_kwh=1.5)
    # Heat 0.75 < loss 0.95, so the drift is floored at 0: min stays 70.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 20.0, RECOVERY, UNIT_F)
    assert limits.min_temp == NORMAL_F.min_temp


def test_heating_loss_ignores_a_warm_outdoors():
    p = _params(c_heat=0.5, max_heat_kwh=1.5)
    # At 90 outdoors: 0.02 * (70 - 90) - 0.05 = -0.45, floored at 0.
    # Drift = 4/3 * 0.75 = 1.0, so 69.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
    assert limits.min_temp == pytest.approx(69.0)


def test_both_sides_at_once():
    p = _params(c_cool=-0.5, max_cool_kwh=1.5, c_heat=0.9, max_heat_kwh=1.5)
    # At 74 outdoors: cooling push 0.02 * (74 - 78) + 0.05 = -0.03 -> 0, drift
    # 4/3 * 0.75 = 1.0; heating loss 0.02 * (70 - 74) - 0.05 = -0.13 -> 0,
    # drift 4/3 * 1.35 = 1.8.
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 74.0, RECOVERY, UNIT_F)
    assert limits.max_temp == pytest.approx(79.0)
    assert limits.min_temp == pytest.approx(68.2)


def test_wrong_sign_cooling_coefficient_uses_its_magnitude():
    # The drift uses |c_cool|, so +0.5 and -0.5 give the same drift. Negating
    # instead (-c_cool) would turn +0.5 into a 0 drift: with -0.75 strength
    # against a 0.29 push, the floor would leave the max at 78. Uncapped
    # values, so the cap cannot hide the difference:
    # 4/3 * (0.5 * 1.5 - 0.29) = 0.6133, so 78.6133.
    neg = _params(c_cool=-0.5, max_cool_kwh=1.5)
    pos = _params(c_cool=0.5, max_cool_kwh=1.5)
    expected = 78.0 + 4 / 3 * (0.75 - 0.29)
    for p in (neg, pos):
        limits = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
        assert limits.max_temp == pytest.approx(expected)
        assert limits.max_temp > NORMAL_F.max_temp


@pytest.mark.parametrize("p", [None, _params(), _params(c_cool=-0.1, c_heat=0.1)])
def test_unoccupied_narrower_than_normal_never_narrows(p):
    unocc = ComfortLimits(72.0, 76.0, 60.0)
    limits = setback_limits(NORMAL_F, unocc, p, 90.0, RECOVERY, UNIT_F)
    assert limits == ComfortLimits(70.0, 78.0, 60.0)


def test_unoccupied_partly_narrower():
    # Unoccupied max wider (82) but min narrower (71): min stays at normal 70.
    unocc = ComfortLimits(71.0, 82.0, 60.0)
    limits = setback_limits(NORMAL_F, unocc, None, 90.0, RECOVERY, UNIT_F)
    assert limits == ComfortLimits(70.0, 80.0, 60.0)


def test_celsius_low_confidence_uses_converted_two_degrees():
    s = defaults_for_unit(UNIT_C)
    normal = limits_at(s, DAY)
    unocc = limits_at(s, DAY, occupied=False)
    delta = temp_delta(UNIT_C, 2.0)  # 1.1 C
    limits = setback_limits(normal, unocc, None, 32.0, RECOVERY, UNIT_C)
    assert limits.max_temp == pytest.approx(normal.max_temp + delta)  # 25.6 + 1.1
    assert limits.min_temp == pytest.approx(normal.min_temp - delta)  # 21.1 - 1.1
    assert limits.max_temp < unocc.max_temp


def test_celsius_strong_cooling_capped_at_unoccupied_max():
    s = defaults_for_unit(UNIT_C)
    normal = limits_at(s, DAY)
    unocc = limits_at(s, DAY, occupied=False)
    p = _params(c_cool=-1.0, max_cool_kwh=2.5)
    # 1.0 * 2.5 = 2.5; push 0.02 * (32 - 25.6) + 0.05 = 0.178.
    # Drift 4/3 * 2.322 = 3.10 > 27.8 - 25.6 = 2.2, so capped at 27.8.
    limits = setback_limits(normal, unocc, p, 32.0, RECOVERY, UNIT_C)
    assert limits.max_temp == unocc.max_temp


@pytest.mark.parametrize(
    "p",
    [
        _params(c_cool=math.nan),
        _params(max_cool_kwh=math.inf),
        _params(a=math.nan),
        _params(c_heat=math.inf),
    ],
)
def test_non_finite_model_values_fall_back_to_shallow_setback(p):
    limits = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
    assert limits == ComfortLimits(68.0, 80.0, UNOCC_F.humidity_goal)


@pytest.mark.parametrize(
    ("recovery", "shown"),
    [
        (timedelta(0), "0:00:00"),
        (timedelta(minutes=-20), "-1 day, 23:40:00"),
        (20, "20"),
        (None, "None"),
    ],
)
def test_setback_rejects_bad_recovery(recovery, shown):
    with pytest.raises(ValueError) as info:
        setback_limits(NORMAL_F, UNOCC_F, None, 90.0, recovery, UNIT_F)
    assert str(info.value) == f"recovery must be a positive timedelta, got {shown}"


@pytest.mark.parametrize(
    ("t_out", "shown"),
    [
        (math.nan, "nan"),
        (math.inf, "inf"),
        (None, "None"),
        ("90", "a value of type str"),
    ],
)
def test_setback_rejects_bad_t_out(t_out, shown):
    with pytest.raises(ValueError) as info:
        setback_limits(NORMAL_F, UNOCC_F, _params(), t_out, RECOVERY, UNIT_F)
    assert str(info.value) == f"t_out must be a finite number, got {shown}"


def test_setback_rejects_bad_unit():
    with pytest.raises(ValueError, match="Unsupported temperature unit: K"):
        setback_limits(NORMAL_F, UNOCC_F, None, 90.0, RECOVERY, "K")


@pytest.mark.parametrize("field", ["min_temp", "max_temp"])
@pytest.mark.parametrize("which", ["normal", "unocc"])
def test_setback_rejects_non_finite_limits(which, field):
    limits = {"normal": NORMAL_F, "unocc": UNOCC_F}
    limits[which] = dataclasses.replace(limits[which], **{field: math.nan})
    with pytest.raises(ValueError, match=f"{which}.{field} must be a finite number"):
        setback_limits(limits["normal"], limits["unocc"], None, 90.0, RECOVERY, UNIT_F)


def test_setback_rejects_non_finite_unoccupied_humidity_goal():
    unocc = dataclasses.replace(UNOCC_F, humidity_goal=math.nan)
    with pytest.raises(ValueError, match="unocc.humidity_goal must be a finite number"):
        setback_limits(NORMAL_F, unocc, None, 90.0, RECOVERY, UNIT_F)


def test_setback_accepts_numpy_and_int_t_out():
    np = pytest.importorskip("numpy")
    p = _params()
    expected = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
    for t_out in (np.float64(90.0), 90):
        got = setback_limits(NORMAL_F, UNOCC_F, p, t_out, RECOVERY, UNIT_F)
        assert got == expected
        assert type(got.max_temp) is float
        assert type(got.min_temp) is float


def test_setback_drifts_include_the_pull_of_the_stored_heat():
    p = dataclasses.replace(_params(max_cool_kwh=1.0), b=0.1)
    plain = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F)
    warm = setback_limits(NORMAL_F, UNOCC_F, p, 90.0, RECOVERY, UNIT_F, mass=NORMAL_F.max_temp + 5)
    steps = RECOVERY / timedelta(minutes=15)
    assert plain.max_temp < UNOCC_F.max_temp
    assert plain.max_temp - warm.max_temp == pytest.approx(
        steps * 0.5
    )
    assert warm.min_temp <= plain.min_temp

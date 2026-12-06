"""Tests for core price parsing, rate schedules, flat rates and price series."""

from __future__ import annotations

import math
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from custom_components.comfort_optimizer.core.prices import (
    flat_prices,
    parse_forecast_attributes,
    price_series,
    schedule_prices,
)
from custom_components.comfort_optimizer.core.types import PricePoint, RatePeriod

TZ = ZoneInfo("America/New_York")
HOUR = timedelta(hours=1)

DISCOUNT = 0.145
NORMAL = 0.175
PEAK = 0.21


def local(y: int, mo: int, d: int, h: int = 0, mi: int = 0, fold: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=TZ, fold=fold)


def hourly_rate(hour: int) -> float:
    """An invented time-of-use day: discount overnight, peak 18:00-21:00."""
    if hour < 5:
        return DISCOUNT
    if 18 <= hour < 21:
        return PEAK
    return NORMAL


def hourly_day(day: datetime) -> list[dict]:
    """Hourly {time, price} dicts for one local day, as ISO strings with offset.

    Hours are stepped in UTC, so a 23- or 25-hour day gets 23 or 25 items.
    """
    items = []
    t = day.astimezone(UTC)
    # Adding a day to an aware ZoneInfo datetime is wall-clock arithmetic, so
    # this is the next local midnight whatever the day's length.
    end = (day + timedelta(days=1)).astimezone(UTC)
    while t < end:
        lt = t.astimezone(TZ)
        items.append({"time": lt.isoformat(), "price": hourly_rate(lt.hour)})
        t += HOUR
    return items


def utc_hourly_items(day: datetime, n: int, base: float = 0.1) -> list[dict]:
    """`n` {time, price} items one real hour apart from `day`, priced
    base, base + 0.01, ... so every hour is distinct. Times are ISO strings in
    New York time with their offset (both 01:00s on a fall-back day)."""
    items = []
    for i in range(n):
        t = (day.astimezone(UTC) + i * HOUR).astimezone(TZ)
        items.append({"time": t.isoformat(), "price": round(base + i / 100, 4)})
    return items


def points_for_day(day: datetime) -> list[PricePoint]:
    return parse_forecast_attributes({"prices_today": hourly_day(day)})


# --- parse_forecast_attributes ---


def test_hourly_time_price_shape_gives_96_steps():
    today = local(2026, 12, 2)
    attrs = {
        "prices_today": hourly_day(today),
        "prices_tomorrow": hourly_day(local(2026, 12, 3)),
    }
    points = parse_forecast_attributes(attrs)
    assert len(points) == 48
    series, used_fallback = price_series(points, today, 96)
    assert len(series) == 96
    assert used_fallback is False
    assert series[0] == DISCOUNT
    assert series[20 * 4] == PEAK
    assert series[12 * 4] == NORMAL
    assert series[21 * 4 - 1] == PEAK
    assert series[21 * 4] == NORMAL


def test_raw_start_end_value_shape_parses():
    attrs = {
        "raw_today": [
            {
                "start": "2026-12-02T00:00:00-05:00",
                "end": "2026-12-02T01:00:00-05:00",
                "value": 0.5,
            },
            {
                "start": datetime(2026, 12, 2, 1, tzinfo=TZ),
                "end": datetime(2026, 12, 2, 2, tzinfo=TZ),
                "value": 0.6,
            },
        ],
        "raw_tomorrow": [
            {
                "start": "2026-12-03T00:00:00Z",
                "end": "2026-12-03T01:00:00Z",
                "value": 0.7,
            },
        ],
    }
    points = parse_forecast_attributes(attrs)
    assert [p.price for p in points] == [0.5, 0.6, 0.7]
    assert points[0].start == local(2026, 12, 2, 0)
    assert points[1].start == local(2026, 12, 2, 1)
    assert points[2].start == datetime(2026, 12, 3, tzinfo=UTC)
    assert all(isinstance(p.price, float) for p in points)


def test_forecast_shape_in_both_item_styles():
    attrs = {
        "forecast": [
            {"time": "2026-12-02T00:00:00-05:00", "price": 0.1},
            {"start": "2026-12-02T01:00:00-05:00", "end": "x", "value": 0.2},
            {"start": "2026-12-02T02:00:00-05:00", "price": 0.3},
            {"time": "2026-12-02T03:00:00-05:00", "value": 0.4},
        ]
    }
    points = parse_forecast_attributes(attrs)
    assert [p.price for p in points] == [0.1, 0.2, 0.3, 0.4]
    assert [p.start.hour for p in points] == [0, 1, 2, 3]


@pytest.mark.parametrize(
    "item",
    [
        {"time": "2026-12-02T05:00:00-05:00", "price": None},
        {"time": "2026-12-02T05:00:00-05:00", "price": "unknown"},
        {"time": "2026-12-02T05:00:00-05:00", "price": "unavailable"},
        {"time": "2026-12-02T05:00:00-05:00", "price": "abc"},
        {"time": "2026-12-02T05:00:00-05:00", "price": "0.21 USD/kWh"},
        {"time": "2026-12-02T05:00:00-05:00", "price": ""},
        {"time": "2026-12-02T05:00:00-05:00", "price": float("nan")},
        {"time": "2026-12-02T05:00:00-05:00", "price": float("inf")},
        {"time": "2026-12-02T05:00:00-05:00", "price": "nan"},
        {"time": "2026-12-02T05:00:00-05:00", "price": "-inf"},
        {"time": "2026-12-02T05:00:00-05:00", "price": True},
        {"time": "2026-12-02T05:00:00-05:00", "price": [0.21]},
        {"time": "2026-12-02T05:00:00-05:00", "price": 10**400},
        {"time": "2026-12-02T05:00:00-05:00", "price": Decimal("NaN")},
        {"time": "2026-12-02T05:00:00-05:00", "price": Decimal("sNaN")},
        {"time": "2026-12-02T05:00:00-05:00", "price": Decimal("Infinity")},
        {"time": "2026-12-02T05:00:00-05:00", "price": complex(0.2, 0)},
        {"time": "2026-12-02T05:00:00-05:00"},
        {"price": 0.21},
        {"time": None, "price": 0.21},
        {"time": "not a time", "price": 0.21},
        {"time": "2026-12-02T05:00:00", "price": 0.21},
        {"time": datetime(2026, 12, 2, 5), "price": 0.21},
        {"time": 1764669600, "price": 0.21},
        None,
        "2026-12-02T05:00:00-05:00",
        0.21,
        ["2026-12-02T05:00:00-05:00", 0.21],
    ],
)
def test_garbage_item_is_skipped(item):
    good = {"time": "2026-12-02T00:00:00-05:00", "price": 0.1}
    points = parse_forecast_attributes({"prices_today": [good, item]})
    assert points == [PricePoint(local(2026, 12, 2, 0), 0.1)]


def test_numeric_string_price_parses():
    points = parse_forecast_attributes(
        {"prices_today": [{"time": "2026-12-02T05:00:00-05:00", "price": " 0.21 "}]}
    )
    assert points == [PricePoint(local(2026, 12, 2, 5), 0.21)]
    assert isinstance(points[0].price, float)


@pytest.mark.parametrize("price", [Decimal("0.2"), Fraction(1, 5)])
def test_decimal_and_fraction_prices_parse(price):
    points = parse_forecast_attributes(
        {"prices_today": [{"time": "2026-12-02T05:00:00-05:00", "price": price}]}
    )
    assert points == [PricePoint(local(2026, 12, 2, 5), 0.2)]
    assert type(points[0].price) is float


def test_numpy_complex_price_is_rejected_not_truncated():
    # float() would silently drop the imaginary part of numpy complex scalars.
    np = pytest.importorskip("numpy")
    for value in (np.complex64(0.2 + 0.5j), np.complex128(0.2 + 0.5j)):
        item = {"time": "2026-12-02T05:00:00-05:00", "price": value}
        assert parse_forecast_attributes({"prices_today": [item]}) == []
        with pytest.raises(ValueError, match="complex"):
            flat_prices(value, local(2026, 12, 2), 1)


def test_decimal_default_and_flat_prices_are_accepted():
    assert flat_prices(Decimal("0.2"), local(2026, 12, 2), 1)[0].price == 0.2
    assert schedule_prices([], local(2026, 12, 2), 1, Decimal("0.2"))[0].price == 0.2


def test_int_price_becomes_float():
    points = parse_forecast_attributes(
        {"prices_today": [{"time": "2026-12-02T05:00:00-05:00", "price": 1}]}
    )
    assert points[0].price == 1.0
    assert type(points[0].price) is float


@pytest.mark.parametrize(
    "attrs",
    [
        {},
        {"prices_today": None},
        {"prices_today": None, "prices_tomorrow": None, "raw_today": None},
        {"prices_today": "unknown"},
        {"prices_today": 3},
        {"prices_today": {"time": "2026-12-02T05:00:00-05:00", "price": 0.2}},
        {"prices_today": []},
        {"forecast": None},
        {"unrelated": [{"time": "2026-12-02T05:00:00-05:00", "price": 0.2}]},
    ],
)
def test_missing_or_unusable_attribute_gives_empty_list(attrs):
    assert parse_forecast_attributes(attrs) == []


@pytest.mark.parametrize("attrs", [None, [], "unknown"])
def test_non_mapping_attributes_give_empty_list(attrs):
    assert parse_forecast_attributes(attrs) == []


def test_tuple_attribute_is_accepted():
    attrs = {"prices_today": ({"time": "2026-12-02T05:00:00-05:00", "price": 0.2},)}
    assert parse_forecast_attributes(attrs) == [PricePoint(local(2026, 12, 2, 5), 0.2)]


def test_dedup_by_start_keeps_first_in_read_order():
    attrs = {
        "forecast": [{"time": "2026-12-02T01:00:00-05:00", "price": 0.9}],
        "raw_today": [{"start": "2026-12-02T01:00:00-05:00", "value": 0.8}],
        "prices_tomorrow": [{"time": "2026-12-02T06:00:00Z", "price": 0.7}],
        "prices_today": [
            {"time": "2026-12-02T01:00:00-05:00", "price": 0.1},
            # Same instant, different offset: still a duplicate.
            {"time": "2026-12-02T06:00:00+00:00", "price": 0.2},
        ],
    }
    points = parse_forecast_attributes(attrs)
    assert [p.price for p in points] == [0.1]
    assert len(points) == 1


def test_result_sorted_by_start():
    attrs = {
        "prices_tomorrow": [{"time": "2026-12-03T00:00:00-05:00", "price": 0.3}],
        "prices_today": [
            {"time": "2026-12-02T02:00:00-05:00", "price": 0.2},
            {"time": "2026-12-02T01:00:00-05:00", "price": 0.1},
        ],
    }
    points = parse_forecast_attributes(attrs)
    assert [p.price for p in points] == [0.1, 0.2, 0.3]


# --- schedule_prices ---

WEEKDAYS = frozenset(range(5))
PEAK_PERIOD = RatePeriod("peak", PEAK, WEEKDAYS, time(18, 0), time(21, 0))


def price_at(points: list[PricePoint], when: datetime) -> float:
    for p in points:
        if p.start == when:
            return p.price
    raise AssertionError(f"no point at {when.isoformat()}")


def test_schedule_weekday_peak_and_weekend_default():
    # 2026-12-04 is a Friday, 2026-12-05 a Saturday.
    points = schedule_prices([PEAK_PERIOD], local(2026, 12, 4), 48, NORMAL)
    assert len(points) == 48
    assert price_at(points, local(2026, 12, 4, 17)) == NORMAL
    assert price_at(points, local(2026, 12, 4, 18)) == PEAK
    assert price_at(points, local(2026, 12, 4, 20)) == PEAK
    assert price_at(points, local(2026, 12, 4, 21)) == NORMAL
    assert price_at(points, local(2026, 12, 5, 19)) == NORMAL


def test_schedule_floors_start_to_the_local_hour():
    points = schedule_prices([PEAK_PERIOD], local(2026, 12, 4, 17, 40), 3, NORMAL)
    assert [p.start for p in points] == [
        local(2026, 12, 4, 17),
        local(2026, 12, 4, 18),
        local(2026, 12, 4, 19),
    ]
    assert [p.price for p in points] == [NORMAL, PEAK, PEAK]


def test_schedule_quarter_hour_points_follow_a_boundary_inside_an_hour():
    half_past = RatePeriod("peak", PEAK, WEEKDAYS, time(13, 30), time(14, 0))
    quarter = timedelta(minutes=15)
    points = schedule_prices([half_past], local(2026, 12, 4, 13, 10), 2, NORMAL, step=quarter)
    assert [p.start for p in points] == [local(2026, 12, 4, 13) + k * quarter for k in range(8)]
    assert [p.price for p in points] == [NORMAL, NORMAL, PEAK, PEAK] + [NORMAL] * 4


def test_schedule_quarter_hour_points_across_friday_to_saturday():
    # 2026-12-04 is a Friday: a weekday period ending at midnight stops there.
    late = RatePeriod("late", PEAK, WEEKDAYS, time(23, 30), time(0, 0))
    quarter = timedelta(minutes=15)
    points = schedule_prices([late], local(2026, 12, 4, 23), 2, NORMAL, step=quarter)
    assert [p.price for p in points] == [NORMAL, NORMAL, PEAK, PEAK] + [NORMAL] * 4
    assert points[4].start == local(2026, 12, 5)


def test_schedule_quarter_hour_points_on_a_23_hour_day():
    quarter = timedelta(minutes=15)
    points = schedule_prices([], local(2026, 3, 8), 23, NORMAL, step=quarter)
    assert len(points) == 23 * 4
    utc = [p.start.astimezone(UTC) for p in points]  # real time, not wall-clock
    assert all(b - a == quarter for a, b in pairwise(utc))


@pytest.mark.parametrize(
    "step", [timedelta(0), timedelta(minutes=-15), timedelta(minutes=7), timedelta(hours=2)]
)
def test_schedule_step_must_divide_an_hour(step):
    with pytest.raises(ValueError, match="step"):
        schedule_prices([], local(2026, 12, 4), 2, NORMAL, step=step)


def test_schedule_first_matching_period_wins():
    periods = [
        RatePeriod("a", 0.3, WEEKDAYS, time(18, 0), time(19, 0)),
        RatePeriod("b", 0.4, WEEKDAYS, time(17, 0), time(21, 0)),
    ]
    points = schedule_prices(periods, local(2026, 12, 4, 17), 4, NORMAL)
    assert [p.price for p in points] == [0.4, 0.3, 0.4, 0.4]


def test_schedule_window_crossing_midnight():
    night = RatePeriod("night", DISCOUNT, frozenset(range(7)), time(23, 0), time(5, 0))
    points = schedule_prices([night], local(2026, 12, 4, 22), 8, NORMAL)
    assert [p.price for p in points] == [NORMAL] + [DISCOUNT] * 6 + [NORMAL]


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (local(2027, 1, 15, 19), PEAK),
        (local(2026, 11, 1, 19), PEAK),  # inclusive start (a Sunday, so all days)
        (local(2027, 3, 1, 19), PEAK),  # inclusive end
        (local(2027, 3, 2, 19), NORMAL),
        (local(2026, 10, 31, 19), NORMAL),
        (local(2026, 6, 15, 19), NORMAL),
    ],
)
def test_schedule_date_range_wraps_new_year(when, expected):
    winter = RatePeriod(
        "winter", PEAK, frozenset(range(7)), time(18, 0), time(21, 0), (11, 1), (3, 1)
    )
    assert schedule_prices([winter], when, 1, NORMAL)[0].price == expected


@pytest.mark.parametrize(
    ("when", "expected"),
    [
        (local(2026, 5, 31, 19), NORMAL),
        (local(2026, 6, 1, 19), PEAK),
        (local(2026, 9, 30, 19), PEAK),
        (local(2026, 10, 1, 19), NORMAL),
    ],
)
def test_schedule_date_range_same_year(when, expected):
    summer = RatePeriod(
        "summer", PEAK, frozenset(range(7)), time(18, 0), time(21, 0), (6, 1), (9, 30)
    )
    assert schedule_prices([summer], when, 1, NORMAL)[0].price == expected


@pytest.mark.parametrize(
    ("date_from", "date_to", "when", "expected"),
    [
        # Both bounds None: all year.
        (None, None, local(2026, 1, 1, 19), PEAK),
        (None, None, local(2026, 7, 15, 19), PEAK),
        (None, None, local(2026, 12, 31, 19), PEAK),
        # Only a start: from it to Dec 31.
        ((6, 1), None, local(2026, 1, 15, 19), NORMAL),
        ((6, 1), None, local(2026, 5, 31, 19), NORMAL),
        ((6, 1), None, local(2026, 6, 1, 19), PEAK),
        ((6, 1), None, local(2026, 7, 1, 19), PEAK),
        ((6, 1), None, local(2026, 12, 31, 19), PEAK),
        # Only an end: from Jan 1 to it.
        (None, (3, 1), local(2026, 1, 1, 19), PEAK),
        (None, (3, 1), local(2026, 3, 1, 19), PEAK),
        (None, (3, 1), local(2026, 3, 2, 19), NORMAL),
        (None, (3, 1), local(2026, 12, 31, 19), NORMAL),
    ],
)
def test_schedule_one_sided_date_bound(date_from, date_to, when, expected):
    period = RatePeriod(
        "p", PEAK, frozenset(range(7)), time(18, 0), time(21, 0), date_from, date_to
    )
    assert schedule_prices([period], when, 1, NORMAL)[0].price == expected


def test_schedule_no_periods_gives_default():
    points = schedule_prices([], local(2026, 12, 4), 24, NORMAL)
    assert [p.price for p in points] == [NORMAL] * 24


def test_schedule_fall_back_day_steps_in_real_hours():  # Review Focus 2
    one_am = RatePeriod("one", PEAK, frozenset(range(7)), time(1, 0), time(2, 0))
    points = schedule_prices([one_am], local(2026, 11, 1), 25, NORMAL)
    assert len(points) == 25
    utc = [p.start.astimezone(UTC) for p in points]
    assert all(b - a == HOUR for a, b in pairwise(utc))
    assert [p.start.hour for p in points[:4]] == [0, 1, 1, 2]
    assert [p.price for p in points[:4]] == [NORMAL, PEAK, PEAK, NORMAL]
    # Fed to the series: 100 quarter-hours, no gaps, no fallback.
    series, used_fallback = price_series(points, local(2026, 11, 1), 100)
    assert used_fallback is False
    assert series[4:12] == [PEAK] * 8


def test_schedule_spring_forward_day_has_23_hours():  # Review Focus 2
    points = schedule_prices([], local(2026, 3, 8), 23, NORMAL)
    assert [p.start.hour for p in points[:4]] == [0, 1, 3, 4]
    assert points[-1].start == local(2026, 3, 8, 23)


def test_schedule_points_are_in_the_start_zone():
    points = schedule_prices([], datetime(2026, 12, 4, 5, tzinfo=UTC).astimezone(TZ), 1, NORMAL)
    assert points[0].start.tzinfo is TZ


# --- flat_prices ---


def test_flat_prices_hourly_from_floored_start():
    points = flat_prices(0.2, local(2026, 12, 4, 7, 45), 3)
    assert points == [
        PricePoint(local(2026, 12, 4, 7), 0.2),
        PricePoint(local(2026, 12, 4, 8), 0.2),
        PricePoint(local(2026, 12, 4, 9), 0.2),
    ]
    assert all(type(p.price) is float for p in flat_prices(1, local(2026, 12, 4), 2))


def test_flat_prices_series_needs_no_fallback():
    start = local(2026, 12, 4, 7, 45)
    series, used_fallback = price_series(flat_prices(0.2, start, 37), start, 144)
    assert series == [0.2] * 144
    assert used_fallback is False


# --- price_series ---


def test_missing_tomorrow_repeats_today_and_flags_fallback():
    today = local(2026, 12, 2)
    points = points_for_day(today)
    start = local(2026, 12, 2, 8)
    series, used_fallback = price_series(points, start, 36 * 4)
    assert len(series) == 144
    assert used_fallback is True
    today_19 = (19 - 8) * 4
    tomorrow_19 = (24 + 19 - 8) * 4
    assert series[tomorrow_19] == series[today_19] == PEAK
    tomorrow_02 = (24 + 2 - 8) * 4
    assert series[tomorrow_02] == DISCOUNT
    assert series == [hourly_rate((8 + i // 4) % 24) for i in range(144)]
    # The same data up to midnight needs no fallback.
    assert price_series(points, start, 16 * 4)[1] is False
    assert price_series(points, start, 16 * 4 + 1)[1] is True


def test_steps_from_flag_before_on_fall_back_without_flagging():
    today, tomorrow = local(2026, 12, 2), local(2026, 12, 3)
    points = points_for_day(today) + points_for_day(tomorrow)
    start = local(2026, 12, 2, 18)
    series, used_fallback = price_series(points, start, 36 * 4, flag_before=local(2026, 12, 4))
    assert used_fallback is False
    # The tail past tomorrow is still estimated from the last known day.
    assert series == [hourly_rate((18 + i // 4) % 24) for i in range(144)]
    # Without the cut-off the same tail is flagged.
    assert price_series(points, start, 36 * 4)[1] is True


def test_flag_before_still_flags_steps_before_it():
    points = points_for_day(local(2026, 12, 2))  # tomorrow is missing
    start = local(2026, 12, 2, 18)
    assert price_series(points, start, 36 * 4, flag_before=local(2026, 12, 4))[1] is True
    # A fallback step at the cut-off is not flagged; one before it is.
    late = local(2026, 12, 2, 23, 45)
    assert price_series(points, late, 2, flag_before=local(2026, 12, 3))[1] is False
    assert price_series(points, late, 2, flag_before=local(2026, 12, 3, 0, 15))[1] is True
    # Steps before the first point are flagged too.
    before = local(2026, 12, 1, 23)
    assert price_series(points, before, 4, flag_before=local(2026, 12, 4))[1] is True


def test_naive_flag_before_raises():
    points = [PricePoint(local(2026, 12, 2), 0.1)]
    with pytest.raises(ValueError, match="time zone"):
        price_series(points, local(2026, 12, 2), 4, flag_before=datetime(2026, 12, 4))


def test_fallback_looks_back_more_than_one_day():
    day = local(2026, 12, 2)
    series, used_fallback = price_series(points_for_day(day), day, 72 * 4)
    assert used_fallback is True
    assert series[(48 + 19) * 4] == PEAK
    assert series[(48 + 12) * 4] == NORMAL


def test_fallback_gives_up_after_seven_days_and_uses_nearest_price():
    points = [
        PricePoint(local(2026, 12, 1, 0), 0.1),
        PricePoint(local(2026, 12, 1, 1), 0.2),
    ]
    # Seven days back from Dec 8 00:30 is Dec 1 00:30: covered.
    assert price_series(points, local(2026, 12, 8, 0, 30), 1) == ([0.1], True)
    # Eight days back would be needed from Dec 9: not searched, so the nearest
    # point's price, which is the last one.
    assert price_series(points, local(2026, 12, 9, 0, 30), 1) == ([0.2], True)


def test_steps_before_first_point_without_other_days_use_nearest_price():
    points = [PricePoint(local(2026, 12, 2, 12), 0.3), PricePoint(local(2026, 12, 2, 13), 0.4)]
    series, used_fallback = price_series(points, local(2026, 12, 2, 11, 30), 8)
    assert series == [0.3, 0.3, 0.3, 0.3, 0.3, 0.3, 0.4, 0.4]
    assert used_fallback is True


def test_steps_before_first_point_look_forward_to_a_later_day():
    tomorrow = local(2026, 12, 3)
    points = parse_forecast_attributes({"prices_tomorrow": utc_hourly_items(tomorrow, 24)})
    series, used_fallback = price_series(points, local(2026, 12, 2), 48 * 4)
    assert used_fallback is True
    assert series[19 * 4] == series[(24 + 19) * 4] == 0.29
    assert series[:96] == series[96:]
    # Only the steps before tomorrow fall back.
    assert price_series(points, tomorrow, 96)[1] is False


def change_points(day: datetime) -> list[dict]:
    """A source that lists only the instants where the rate changes."""
    return [
        {"time": day.replace(hour=h).isoformat(), "price": price}
        for h, price in ((0, 0.1), (7, 0.2), (18, 0.3), (21, 0.2))
    ]


def test_change_point_source_carries_each_rate_forward():
    today, tomorrow = local(2026, 12, 2), local(2026, 12, 3)
    points = parse_forecast_attributes(
        {"prices_today": change_points(today), "prices_tomorrow": change_points(tomorrow)}
    )
    # Coverage runs to tomorrow 21:00 plus the last gap (3 h): midnight.
    series, used_fallback = price_series(points, today, 48 * 4)
    assert used_fallback is False
    assert series[15 * 4] == 0.2  # 15:00, 8 h after the 07:00 change
    assert series[19 * 4 + 2] == 0.3  # 19:30
    assert series[(24 + 15) * 4] == 0.2
    expected_day = [0.1] * 28 + [0.2] * 44 + [0.3] * 12 + [0.2] * 12
    assert series == expected_day * 2
    # One more step is past coverage.
    assert price_series(points, today, 48 * 4 + 1)[1] is True


def test_mixed_resolution_is_not_flagged():
    today, tomorrow = local(2026, 12, 2), local(2026, 12, 3)
    quarter = timedelta(minutes=15)
    quarter_hourly = [
        {"time": (today + i * quarter).isoformat(), "price": round(1 + i / 1000, 4)}
        for i in range(96)
    ]
    attrs = {
        "prices_today": quarter_hourly,
        "prices_tomorrow": utc_hourly_items(tomorrow, 24, base=2.0),
    }
    points = parse_forecast_attributes(attrs)
    assert len(points) == 120
    series, used_fallback = price_series(points, today, 48 * 4)
    assert used_fallback is False
    assert series[5] == 1.005
    assert series[(24 + 23) * 4 + 3] == 2.23  # 23:45 tomorrow: inside the last hour
    # Coverage after the last hourly point lasts its last gap, 1 h.
    assert price_series(points, tomorrow.replace(hour=23, minute=55), 1, timedelta(minutes=5)) == (
        [2.23],
        False,
    )
    assert price_series(points, local(2026, 12, 4), 1)[1] is True


def test_coverage_after_last_point_is_the_last_gap():
    start = local(2026, 12, 2, 0)
    five = timedelta(minutes=5)
    # Hourly points, then a 30-minute last gap: coverage ends at 04:00, not at
    # 04:30 (the most common gap) or 03:45 (some shorter width).
    points = [
        PricePoint(start, 0.1),
        PricePoint(start + HOUR, 0.2),
        PricePoint(start + 2 * HOUR, 0.3),
        PricePoint(start + 3 * HOUR, 0.4),
        PricePoint(start + 3.5 * HOUR, 0.5),
    ]
    # Strictly inside a window, between points.
    assert price_series(points, local(2026, 12, 2, 1, 20), 1) == ([0.2], False)
    # 03:30 to 03:55 in 5-minute steps: all covered.
    series, used_fallback = price_series(points, local(2026, 12, 2, 3, 30), 6, five)
    assert (series, used_fallback) == ([0.5] * 6, False)
    assert price_series(points, local(2026, 12, 2, 3, 55), 1, five) == ([0.5], False)
    # 04:00 is the first instant past coverage.
    assert price_series(points, local(2026, 12, 2, 4, 0), 1, five)[1] is True
    assert price_series(points, local(2026, 12, 2, 3, 30), 7, five)[1] is True


def test_single_point_covers_one_hour():
    start = local(2026, 12, 2, 0)
    points = [PricePoint(start, 0.1)]
    assert price_series(points, start, 4) == ([0.1] * 4, False)
    assert price_series(points, start + timedelta(minutes=55), 1, timedelta(minutes=5)) == (
        [0.1],
        False,
    )
    assert price_series(points, start, 5)[1] is True


def test_unsorted_and_duplicate_points_are_handled():
    a = local(2026, 12, 2, 0)
    points = [
        PricePoint(a + HOUR, 0.2),
        PricePoint(a, 0.1),
        PricePoint(a.astimezone(UTC), 0.9),  # same instant as `a`: first kept
    ]
    assert price_series(points, a, 8) == ([0.1] * 4 + [0.2] * 4, False)


def test_start_in_another_zone_uses_that_zone_for_fallback():
    # The same instants as a New York day, but the caller's zone is UTC, so the
    # fallback repeats by UTC wall-clock time.
    day = local(2026, 12, 2)
    points = points_for_day(day)
    start_utc = day.astimezone(UTC)
    series, used_fallback = price_series(points, start_utc, 48 * 4)
    assert used_fallback is True
    # The covered part is the same whatever the zone: 19 h after the start is
    # 19:00 in New York.
    assert series[19 * 4] == PEAK
    # 24 h after the start (05:00 UTC the next day) is past coverage and
    # repeats 05:00 UTC the day before, which is 00:00 in New York.
    assert series[24 * 4] == DISCOUNT


def test_series_dst_fall_back_day_25_hours():  # Review Focus 2
    midnight = local(2026, 11, 1)
    items = utc_hourly_items(midnight, 25)
    assert items[1]["time"] == "2026-11-01T01:00:00-04:00"
    assert items[2]["time"] == "2026-11-01T01:00:00-05:00"
    points = parse_forecast_attributes({"prices_today": items})
    assert len(points) == 25
    series, used_fallback = price_series(points, midnight, 100)
    assert len(series) == 100
    assert used_fallback is False
    assert series[4] == 0.11  # 01:00 EDT
    assert series[8] == 0.12  # 01:00 EST
    assert series[4] != series[8]
    assert series[99] == 0.34


def test_series_dst_fall_back_day_with_one_01_listed():  # Review Focus 2
    midnight = local(2026, 11, 1)
    items = utc_hourly_items(midnight, 25)
    del items[2]  # the source omits the repeated 01:00 (EST)
    points = parse_forecast_attributes({"prices_today": items})
    assert len(points) == 24
    series, used_fallback = price_series(points, midnight, 100)
    assert used_fallback is False
    assert series[4:12] == [0.11] * 8  # both 01:00 hours carry the one price
    assert series[12] == 0.13  # 02:00 EST


def test_series_dst_spring_forward_day_23_hours():  # Review Focus 2
    day = local(2026, 3, 8)
    points = parse_forecast_attributes({"prices_today": hourly_day(day)})
    assert len(points) == 23
    series, used_fallback = price_series(points, day, 92)
    assert used_fallback is False
    assert len(series) == 92


def test_fallback_onto_spring_forward_day_nonexistent_time():  # Review Focus 2
    day = local(2026, 3, 8)
    items = utc_hourly_items(day, 23)
    points = parse_forecast_attributes({"prices_today": items})
    # 2026-03-09 02:30 looks back to 2026-03-08 02:30, which does not exist.
    # It is read as 02:30 EST, the instant 03:30 EDT, inside the 03:00 hour.
    start = local(2026, 3, 9, 2, 30)
    series, used_fallback = price_series(points, start, 1)
    assert used_fallback is True
    assert series == [0.12]


def test_fallback_onto_fall_back_day_uses_first_occurrence():  # Review Focus 2
    midnight = local(2026, 11, 1)
    items = utc_hourly_items(midnight, 25)
    points = parse_forecast_attributes({"prices_today": items})
    series, used_fallback = price_series(points, local(2026, 11, 2), 24 * 4)
    assert used_fallback is True
    assert series[0] == 0.1  # 00:00
    assert series[4] == 0.11  # 01:00 -> 01:00 EDT, the first occurrence
    assert series[8] == 0.13  # 02:00 -> 02:00 EST
    assert series[23 * 4] == 0.34  # 23:00


# --- validation ---


def test_empty_points_raise():
    with pytest.raises(ValueError, match="no price points"):
        price_series([], local(2026, 12, 2), 4)


@pytest.mark.parametrize("steps", [0, -1, 1.5, True, "4", None])
def test_bad_steps_raise(steps):
    with pytest.raises(ValueError, match="steps"):
        price_series([PricePoint(local(2026, 12, 2), 0.1)], local(2026, 12, 2), steps)


@pytest.mark.parametrize("step", [timedelta(0), timedelta(minutes=-15), 15, None])
def test_bad_step_raises(step):
    with pytest.raises(ValueError, match="step"):
        price_series([PricePoint(local(2026, 12, 2), 0.1)], local(2026, 12, 2), 4, step)


@pytest.mark.parametrize("hours", [0, -1, 1.5, True, "4", None])
def test_bad_hours_raise(hours):
    with pytest.raises(ValueError, match="hours"):
        schedule_prices([], local(2026, 12, 2), hours, NORMAL)
    with pytest.raises(ValueError, match="hours"):
        flat_prices(NORMAL, local(2026, 12, 2), hours)


def test_naive_start_raises():
    naive = datetime(2026, 12, 2)
    with pytest.raises(ValueError, match="time zone"):
        price_series([PricePoint(local(2026, 12, 2), 0.1)], naive, 4)
    with pytest.raises(ValueError, match="time zone"):
        schedule_prices([], naive, 4, NORMAL)
    with pytest.raises(ValueError, match="time zone"):
        flat_prices(NORMAL, naive, 4)


@pytest.mark.parametrize(
    "bad",
    [math.nan, math.inf, -math.inf, "0.2", None, True, Decimal("NaN"), Decimal("sNaN"), 0.2j],
)
def test_bad_default_or_flat_price_raises(bad):
    with pytest.raises(ValueError, match="price"):
        schedule_prices([], local(2026, 12, 2), 4, bad)
    with pytest.raises(ValueError, match="price"):
        flat_prices(bad, local(2026, 12, 2), 4)


def test_bad_period_price_raises():
    bad = RatePeriod("bad", math.nan, WEEKDAYS, time(18, 0), time(21, 0))
    with pytest.raises(ValueError, match="bad"):
        schedule_prices([bad], local(2026, 12, 2), 4, NORMAL)


def test_bad_point_raises():
    with pytest.raises(ValueError, match="time zone"):
        price_series([PricePoint(datetime(2026, 12, 2), 0.1)], local(2026, 12, 2), 4)
    with pytest.raises(ValueError, match="price"):
        price_series([PricePoint(local(2026, 12, 2), math.nan)], local(2026, 12, 2), 4)


@pytest.mark.parametrize("huge", [Decimal("1e400"), Decimal("-1e400"), 10**400])
def test_huge_finite_price_is_reported_as_too_large(huge):
    with pytest.raises(ValueError, match="too large for a float"):
        flat_prices(huge, local(2026, 12, 2), 1)


def test_infinite_decimal_price_is_reported_as_inf():
    with pytest.raises(ValueError, match="got inf"):
        flat_prices(Decimal("Infinity"), local(2026, 12, 2), 1)


def test_error_message_has_no_numpy_repr():
    np = pytest.importorskip("numpy")
    with pytest.raises(ValueError) as err:
        flat_prices(np.float64("nan"), local(2026, 12, 2), 4)
    assert "np." not in str(err.value)
    assert "nan" in str(err.value)


_NONE_START = datetime(2026, 12, 2, tzinfo=UTC)
_NONE_POINTS = [PricePoint(_NONE_START, 0.1)]


@pytest.mark.parametrize(
    ("call", "expected"),
    [
        (
            lambda: price_series(_NONE_POINTS, _NONE_START, 4, None),
            "step must be a positive timedelta, got None",
        ),
        (
            lambda: price_series(_NONE_POINTS, _NONE_START, None),
            "steps must be a positive integer, got None",
        ),
        (
            lambda: price_series([PricePoint(_NONE_START, None)], _NONE_START, 4),
            "Every price point's price must be a finite number, got None",
        ),
        (
            lambda: flat_prices(None, _NONE_START, 1),
            "price must be a finite number, got None",
        ),
    ],
    ids=["step", "steps", "point-price", "flat-price"],
)
def test_none_arguments_are_reported_as_none(call, expected):
    with pytest.raises(ValueError) as err:
        call()
    assert str(err.value) == expected

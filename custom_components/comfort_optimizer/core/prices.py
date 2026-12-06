"""Electricity prices: forecast attributes, UI rate schedules and flat rates.

Every price source becomes a list of PricePoint, and `price_series` turns any
such list into one price per planner step (see its docstring for the coverage
and fallback rules). Format-specific parsing lives only in this module, as
small adapters, so new formats never touch the planner.

Time zones: every datetime here is time-zone aware. "Local" means the zone of
the `start` the caller passes, which is the home's zone. Steps are stepped in
real time (UTC), so DST days get 23 or 25 hours of steps, and wall-clock rules
(rate periods, and the fallback's "same wall-clock time on another day",
searched back then forward) use local time.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

from .comfort import in_window
from .types import PricePoint, RatePeriod
from .validation import (
    check_aware,
    check_finite,
    check_positive_int,
    check_positive_timedelta,
    is_aware,
    parse_finite_float,
)

DEFAULT_STEP = timedelta(minutes=15)

_HOUR = timedelta(hours=1)
# How many days back, then forward, the fallback searches for the same local
# wall-clock time.
_FALLBACK_DAYS = 7

# Attributes read by parse_forecast_attributes, in priority order. A later
# attribute never overrides a point an earlier one already gave.
#   prices_today / prices_tomorrow: lists of {time|start, price|value}
#   raw_today / raw_tomorrow: lists of {start, end, value} (Nord Pool style)
#   forecast: a list in either item shape
_FORECAST_ATTRS = (
    "prices_today",
    "prices_tomorrow",
    "raw_today",
    "raw_tomorrow",
    "forecast",
)
_TIME_KEYS = ("time", "start")
_PRICE_KEYS = ("price", "value")


# --- Parsing forecast attributes ---


def parse_forecast_attributes(attrs: Mapping[str, Any]) -> list[PricePoint]:
    """Read price points from a price sensor's state attributes.

    Items that cannot be parsed are skipped: a non-mapping item, a missing,
    naive or malformed timestamp, or a price that is not a finite number
    (None, "unknown", "0.21 USD/kWh", nan, a bool, a complex number). Any
    other real number is accepted (int, float, Decimal, Fraction, numpy), and
    so is a plain numeric string ("0.21"), since some integrations stringify
    numbers.
    The result is sorted by start; when two items share a start instant, the
    first one read is kept.
    """
    if not isinstance(attrs, Mapping):
        return []
    found: dict[datetime, PricePoint] = {}
    for name in _FORECAST_ATTRS:
        items = attrs.get(name)
        if not isinstance(items, (list, tuple)):
            continue
        for item in items:
            point = _parse_item(item)
            if point is not None:
                found.setdefault(point.start.astimezone(UTC), point)
    return [found[key] for key in sorted(found)]


def _parse_item(item: Any) -> PricePoint | None:
    if not isinstance(item, Mapping):
        return None
    start = _parse_start(_first_present(item, _TIME_KEYS))
    price = parse_finite_float(_first_present(item, _PRICE_KEYS))
    if start is None or price is None:
        return None
    return PricePoint(start, price)


def _first_present(item: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    """Return the value of the first key in `keys` that is present and not None."""
    for key in keys:
        value = item.get(key)
        if value is not None:
            return value
    return None


def _parse_start(value: Any) -> datetime | None:
    """Return an aware datetime, or None. Naive times are skipped: they cannot
    be placed on the timeline safely."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if isinstance(value, datetime) and is_aware(value):
        return value
    return None


# --- Rate schedules and flat rates ---


def schedule_prices(
    periods: Sequence[RatePeriod],
    start: datetime,
    hours: int,
    default_price: float,
    *,
    step: timedelta = _HOUR,
) -> list[PricePoint]:
    """Return points over `hours` hours, one per `step`, priced by a UI rate schedule.

    The first point is `start` floored to the local hour. Points are `step`
    apart in real time (one hour by default, so a DST day gets 23 or 25 of
    them); `step` must divide an hour. Each point takes the price of the
    first period that matches its local weekday, wall-clock time and
    (month, day) at the point's start; otherwise `default_price`. A step of
    15 minutes follows a period boundary inside an hour (13:30, say).
    """
    zone = check_aware(start, "start")
    hours = check_positive_int(hours, "hours")
    check_positive_timedelta(step, "step")
    if _HOUR % step:
        raise ValueError("The step must divide an hour")
    default = check_finite(default_price, "default_price")
    period_prices = [
        check_finite(period.price, f'Price of rate period "{period.name}"')
        for period in periods
    ]
    points = []
    for when in _hourly(start, zone, hours, step):
        price = default
        for period, period_price in zip(periods, period_prices, strict=True):
            if _period_matches(period, when):
                price = period_price
                break
        points.append(PricePoint(when, price))
    return points


def flat_prices(price: float, start: datetime, hours: int) -> list[PricePoint]:
    """Return `hours` hourly points at one price, from `start` floored to the hour."""
    zone = check_aware(start, "start")
    hours = check_positive_int(hours, "hours")
    value = check_finite(price, "price")
    return [PricePoint(when, value) for when in _hourly(start, zone, hours)]


def _hourly(
    start: datetime, zone: tzinfo, hours: int, step: timedelta = _HOUR
) -> list[datetime]:
    """Times in `zone` `step` apart in real time over `hours` hours, from `start`
    floored to the local hour."""
    base = start.replace(minute=0, second=0, microsecond=0).astimezone(UTC)
    return [(base + i * step).astimezone(zone) for i in range(hours * (_HOUR // step))]


def _period_matches(period: RatePeriod, local_dt: datetime) -> bool:
    return (
        local_dt.weekday() in period.weekdays
        and in_window(local_dt, period.start, period.end)
        and _in_date_range(
            (local_dt.month, local_dt.day), period.date_from, period.date_to
        )
    )


def _in_date_range(
    month_day: tuple[int, int],
    date_from: tuple[int, int] | None,
    date_to: tuple[int, int] | None,
) -> bool:
    """Inclusive (month, day) range that wraps the new year when from > to.

    A missing bound is open: no `date_from` starts the range on Jan 1, no
    `date_to` ends it on Dec 31, and neither means all year.
    """
    if date_from is None and date_to is None:
        return True
    if date_to is None:
        return month_day >= tuple(date_from)
    if date_from is None:
        return month_day <= tuple(date_to)
    lo, hi = tuple(date_from), tuple(date_to)
    if lo <= hi:
        return lo <= month_day <= hi
    return month_day >= lo or month_day <= hi


# --- Price series ---


def price_series(
    points: Sequence[PricePoint],
    start: datetime,
    steps: int,
    step: timedelta = DEFAULT_STEP,
    *,
    flag_before: datetime | None = None,
) -> tuple[list[float], bool]:
    """Return the price at each of `steps` steps from `start`, and `used_fallback`.

    Step i is the instant `start + i*step`, in real time. Coverage runs from
    the first point to the last point plus the last gap (the last point's
    start minus the second-last's), or plus 1 hour for a single point. Using
    the last gap keeps mixed resolution (15-minute today, hourly tomorrow)
    covered to the end.

    A covered step takes the price of the latest point at or before it: a
    step function. Gaps between points carry the earlier price forward
    unflagged, whatever their length, which is right for sources that list
    only the instants where the rate changes, and for a fall-back day that
    lists the repeated hour once.

    A step outside coverage (before the first point, or at or after the end)
    falls back, and `used_fallback` is True. It takes the price at the same
    local wall-clock time on the nearest covered day, searching 1 to 7 days
    back first, then 1 to 7 days forward. If none is covered, it takes the
    first point's price before the data, or the last point's after it. A
    wall-clock time that does not exist on the other day (DST spring-forward)
    is read with the pre-transition offset, and an ambiguous one (fall-back)
    as its first occurrence.

    With `flag_before`, only fallback steps before that instant set
    `used_fallback`; later ones are still estimated the same way. This is for
    a horizon that runs past the last day a source ever publishes.

    Raises ValueError for an empty `points`, a naive `start` or `flag_before`,
    a non-positive `steps` or `step`, or a point with a naive start or a
    non-finite price.
    """
    zone = check_aware(start, "start")
    steps = check_positive_int(steps, "steps")
    check_positive_timedelta(step, "step")
    if flag_before is not None:
        check_aware(flag_before, "flag_before")
        flag_before = flag_before.astimezone(UTC)
    if not points:
        raise ValueError("There are no price points to build a price series from")

    times, prices = _normalise(points)
    first = times[0]
    last_gap = times[-1] - times[-2] if len(times) > 1 else _HOUR
    coverage_end = times[-1] + last_gap

    def covered(instant: datetime) -> bool:
        return first <= instant < coverage_end

    def lookup(instant: datetime) -> float:
        return prices[bisect_right(times, instant) - 1]

    def nearest(instant: datetime) -> float:
        # Only called outside coverage: before the data or after it.
        return prices[0] if instant < first else prices[-1]

    start_utc = start.astimezone(UTC)
    series: list[float] = []
    used_fallback = False
    for i in range(steps):
        instant = start_utc + i * step
        if covered(instant):
            series.append(lookup(instant))
            continue
        if flag_before is None or instant < flag_before:
            used_fallback = True
        other_day = _same_wall_time_other_day(instant, zone, covered)
        series.append(lookup(other_day) if other_day is not None else nearest(instant))
    return series, used_fallback


def _normalise(points: Sequence[PricePoint]) -> tuple[list[datetime], list[float]]:
    """Validate points; return UTC start times (sorted, unique) and their prices.

    When two points share a start instant, the first one given is kept.
    """
    by_start: dict[datetime, float] = {}
    for point in points:
        check_aware(point.start, "Every price point's start")
        price = check_finite(point.price, "Every price point's price")
        by_start.setdefault(point.start.astimezone(UTC), price)
    times = sorted(by_start)
    return times, [by_start[t] for t in times]


def _same_wall_time_other_day(
    instant: datetime,
    local_zone: tzinfo,
    covered: Callable[[datetime], bool],
) -> datetime | None:
    """The same local wall-clock time on the nearest covered day, in UTC.

    Searches 1..7 days back, then 1..7 days forward; None if none is covered.
    Coverage is one interval, so a step after it can only match going back
    and a step before it only going forward; the order is the documented
    policy, not a tie-break.
    """
    wall = instant.astimezone(local_zone)
    back = range(-1, -_FALLBACK_DAYS - 1, -1)
    forward = range(1, _FALLBACK_DAYS + 1)
    for days in (*back, *forward):
        day = wall.date() + timedelta(days=days)
        candidate = datetime(
            day.year,
            day.month,
            day.day,
            wall.hour,
            wall.minute,
            wall.second,
            wall.microsecond,
            tzinfo=local_zone,
            fold=0,
        ).astimezone(UTC)
        if covered(candidate):
            return candidate
    return None

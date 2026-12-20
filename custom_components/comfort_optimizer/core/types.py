"""Plain data types shared by the core modules and the integration layer.

Every type is a frozen, slotted dataclass. Temperatures are in the home's unit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Literal


@dataclass(frozen=True, slots=True)
class ComfortLimits:
    """Comfort limits that apply at one moment."""

    min_temp: float
    max_temp: float
    humidity_goal: float


@dataclass(frozen=True, slots=True)
class ComfortSettings:
    """Comfort rules for a home or a zone. Defaults are in degrees F."""

    max_temp: float = 78
    min_temp_awake: float = 70
    min_temp_asleep: float = 67
    sleep_start: time = time(23, 0)
    sleep_end: time = time(6, 0)
    humidity_goal: float = 55
    unocc_max_temp: float = 82
    unocc_min_temp: float = 64
    unocc_humidity_goal: float = 60
    precondition_limit: float = 74
    dehum_cool_floor: float = 74
    dehum_max_overcool: float = 2.0
    quiet_start: time = time(22, 0)
    quiet_end: time = time(7, 0)


@dataclass(frozen=True, slots=True)
class PricePoint:
    """An electricity price that takes effect at `start` (time-zone aware).

    How long it applies is decided by `prices.price_series`: until the next
    point, and after the last point for as long as the last gap between
    points (1 hour if there is only one point).
    """

    start: datetime
    price: float


@dataclass(frozen=True, slots=True)
class RatePeriod:
    """A named rate from a schedule entered in the UI.

    It applies on `weekdays` (0 = Monday) during the local wall-clock window
    [start, end), which crosses midnight when end is earlier than start.
    `date_from` and `date_to` are optional (month, day) bounds, both inclusive;
    the range wraps across the new year when `date_from` is later than
    `date_to`. A missing bound is open: only `date_from` means from it to
    Dec 31, only `date_to` means Jan 1 to it, and neither means all year.
    """

    name: str
    price: float
    weekdays: frozenset[int]
    start: time
    end: time
    date_from: tuple[int, int] | None = None
    date_to: tuple[int, int] | None = None


@dataclass(frozen=True, slots=True)
class Sample:
    """One fixed step of resampled history (see `samples.resample`).

    `t` is the step start, in UTC. Temperatures are the time-weighted averages
    over the step, in the home's unit. Energies are kWh used within the step.
    `rh_in` and `dew_out` are None when no value is available for the step,
    and `occupied` is None when no occupancy sensor is configured.
    """

    t: datetime
    t_in: float
    t_out: float
    e_cool: float
    e_heat: float
    rh_in: float | None
    dew_out: float | None
    e_dehum: float
    occupied: bool | None


@dataclass(frozen=True, slots=True)
class ThermalParams:
    """A fitted first-order thermal model of one zone (see `model.fit_thermal`).

    Per 15-minute step: T_in[k+1] = T_in[k] + a*(T_out[k] - T_in[k]) + g
    + c_cool*E_cool[k] + c_heat*E_heat[k], where T_in is a step's average
    indoor temperature and T_out, E_cool and E_heat are the interval drivers
    between two consecutive step averages (in history, the mean of the two
    steps' values; a planner passes the step's own planned energy and outdoor
    temperature). Temperatures are in the home's unit and energies in kWh per
    step, so `c_cool` (normally < 0) and `c_heat` (normally > 0) are degrees
    per kWh per step. `max_cool_kwh` and `max_heat_kwh` are the 95th
    percentile of non-zero step energy. `rmse` is the 4-hour-ahead indoor
    temperature RMSE over the last 7 days, in the home's unit, or None when no
    complete 4-hour window exists. `n_samples` is the number of consecutive
    sample pairs the fit used.
    """

    a: float
    g: float
    c_cool: float
    c_heat: float
    max_cool_kwh: float
    max_heat_kwh: float
    rmse: float | None
    n_samples: int
    low_confidence: bool
    fitted_at: datetime
    b: float = 0.0  # pull toward the stored heat; 0 means unused
    rmse_simple: float | None = None  # rmse of the model without it


@dataclass(frozen=True, slots=True)
class HumidityParams:
    """A fitted indoor humidity model of one zone (see `humidity.fit_humidity`).

    Per 15-minute step: RH[k+1] = RH[k] + k_out*(rh_at(T_in[k], Dew_out[k])
    - RH[k]) + k_cool*E_cool[k] + k_dehum*E_dehum[k], where RH is a step's
    average indoor relative humidity (%) and T_in, Dew_out, E_cool and E_dehum
    are the interval drivers between two consecutive step averages (in
    history, the mean of the two steps' values; a planner passes the step's
    own planned values). `k_out` (between 0 and 1) is the fraction of the gap
    to the humidity that outdoor air would have indoors, closed per step.
    `k_cool` and `k_dehum` (<= 0; 0.0 when the mode was missing or fitted with
    the wrong sign) are %RH per kWh per step. `rmse` is the 4-hour-ahead
    indoor RH RMSE over the last 7 days, in %RH, or None when no complete
    4-hour window exists. `n_samples` is the number of consecutive sample
    pairs the fit used.
    """

    k_out: float
    k_cool: float
    k_dehum: float
    rmse: float | None
    n_samples: int


@dataclass(frozen=True, slots=True)
class PlanInput:
    """Everything `planner.plan_zone` needs to plan one zone.

    `start` is the start of step 0 (time-zone aware; the home's local zone, so
    reason times read as local). `t_in` is the indoor temperature now.
    `params` is the fitted thermal model, or None for the cautious surrogate.
    `t_out`, `prices` and `limits` hold one entry per step (N >= 1 steps of
    length `step`): the forecast outdoor temperature, the electricity price
    per kWh and the comfort limits of each step. `precondition_limit` bounds
    pre-cooling (no cooling below it) and pre-heating (no heating above it)
    unless the comfort limits themselves require going further.
    `supports_range` is True for a thermostat with a heat/cool range, and
    `min_gap` (>= 0) is the smallest low-to-high gap it accepts. `prev_mode`
    is the HVAC mode last set ("cool", "heat" or "heat_cool"), or None.
    `mass` is the stored-heat temperature now (`model.stored_heat`), or None.
    Temperatures are in `unit`.
    """

    start: datetime
    t_in: float
    params: ThermalParams | None
    t_out: list[float]
    prices: list[float]
    limits: list[ComfortLimits]
    unit: str
    precondition_limit: float
    supports_range: bool
    min_gap: float
    step: timedelta = timedelta(minutes=15)
    prev_mode: str | None = None
    mass: float | None = None


@dataclass(frozen=True, slots=True)
class PlanStep:
    """One step of a plan.

    `t` is the step start (in `PlanInput.start`'s zone). `low` and `high` are
    the step's comfort limits, `t_pred` the predicted indoor temperature at
    the step start (step 0: `PlanInput.t_in` itself), `price` the step's
    price, and `e_cool` / `e_heat` the planned kWh within the step (at most
    one of them is non-zero).
    """

    t: datetime
    low: float
    high: float
    t_pred: float
    price: float
    e_cool: float
    e_heat: float


@dataclass(frozen=True, slots=True)
class Plan:
    """The result of `planner.plan_zone` for one zone.

    `low` / `high` are the thermostat band to set now and `hvac_mode` the
    mode ("heat_cool", "heat" or "cool"); a single-setpoint thermostat uses
    `high` when cooling and `low` when heating. `reason` is a short plain-ASCII
    explanation. `cost` is the planned energy cost (sum of kWh x price; no
    penalties). The caller always applies `low` / `high` / `hvac_mode` when
    a plan is returned: it is the best the zone can do even when comfort is
    out of reach. `feasible` False only means "comfort at risk" (some state
    leaves limits it was inside, or the horizon ends outside them), for
    status and alerts; `planner.safe_band` is only for when no plan can be
    made at all. `margin` is the comfort safety margin used, in the home's
    unit.
    """

    steps: list[PlanStep]
    low: float
    high: float
    hvac_mode: str
    reason: str
    cost: float
    feasible: bool
    margin: float


@dataclass(frozen=True, slots=True)
class ForecastPoint:
    """One point of the outdoor weather forecast, starting at `t`.

    `t` is time-zone aware; a point applies from `t` until the next point.
    `temp` and `dew_point` are in the home's unit, `humidity` is outdoor
    relative humidity (%), `precip_probability` is the chance of
    precipitation (%) and `precipitation` the forecast amount (any unit;
    only "more than 0" matters). Every field but `t` and `temp` is None when
    the forecast does not provide it.
    """

    t: datetime
    temp: float
    dew_point: float | None
    humidity: float | None
    precip_probability: float | None
    precipitation: float | None


@dataclass(frozen=True, slots=True)
class ZoneSnapshot:
    """One zone as the window advice sees it now (see `windows`).

    `t_in` is the indoor temperature (home's unit) and `rh_in` the indoor
    relative humidity (%), or None when the zone has no humidity source.
    `limits` are the zone's comfort limits now. `regime` is what the zone's
    plan is doing now: "cool", "heat" or "idle".
    """

    zone_id: str
    t_in: float
    rh_in: float | None
    limits: ComfortLimits
    regime: Literal["cool", "heat", "idle"]


# Home Assistant state history for one entity: (time-zone-aware time, state string).
RawSeries = list[tuple[datetime, str]]

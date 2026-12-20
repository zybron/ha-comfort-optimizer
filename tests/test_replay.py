"""Tests for the replay harness (tools/replay.py, Task 18).

Core-only: these run without Home Assistant (locally with
`py -3.14 -m pytest tests/test_replay.py`) as well as in the full suite.

The synthetic history comes from the Task 6 synthetic house
(tests/core/test_model.py: its true parameters, outdoor sine and sensor
quantisation), here run by a simple fixed-setpoint thermostat and written out
as Home Assistant would export it. Entity ids are invented.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from tests.core._stubs import register_bare_packages

# tests/core/test_model.py imports the core by its package path; without
# Home Assistant installed that needs the bare parent packages (with it
# installed this does nothing).
register_bare_packages()

from custom_components.comfort_optimizer.core.psychro import rh_at  # noqa: E402
from custom_components.comfort_optimizer.core.validation import UNIT_F  # noqa: E402
from tests.core.test_model import (  # noqa: E402
    DAY,
    QUANTUM,
    SEED,
    SUB,
    TRUE_A,
    TRUE_C_COOL,
    TRUE_C_HEAT,
    TRUE_G,
    _t_out,
)

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "replay.py"


def _load_replay() -> Any:
    spec = importlib.util.spec_from_file_location("comfort_replay", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["comfort_replay"] = module
    spec.loader.exec_module(module)
    return module


replay = _load_replay()

# The synthetic home (invented entity ids).
T_IN = "climate.synth_main|current_temperature"
ACTION = "climate.synth_main|hvac_action"
POWER = "sensor.synth_hvac_power"
RH_IN = "sensor.synth_indoor_humidity"
ROLES = {
    "entities": {T_IN: "t_in", ACTION: "hvac_action", POWER: "power"},
    "power_kind": "W",
    "rated_kw": 2.4,
}
LOCAL = timezone(timedelta(hours=-4))
START = datetime(2026, 7, 1, tzinfo=LOCAL)
# The fixed-setpoint thermostat: heat below 71 F, cool above 75 F, at a fixed
# 2.4 kW (0.6 kWh per 15-minute step).
HEAT_AT = 71.0
COOL_AT = 75.0
KWH = 0.6
# Outdoor daily sine (F) and the time-of-use prices ($/kWh).
T_OUT_LO = 60.0
T_OUT_HI = 90.0
OFF_PEAK = 0.10
PEAK = 0.30
PEAK_HOURS = (14, 19)
# make_samples' default noise (sd per step) and sensor noise (sd per reading).
NOISE = 0.05
SENSOR_NOISE = 0.02
# The synthetic indoor humidity: the fraction of the gap to the outdoor air's
# humidity closed per step, and %RH per kWh of cooling.
TRUE_K_OUT = 0.03
TRUE_K_COOL = -1.5


def _iso(when: datetime, utc: bool = False) -> str:
    """HA-style ISO time: local offset, or UTC with a Z."""
    if utc:
        return when.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return when.astimezone(LOCAL).isoformat()


def _write(path: Path, header: list[str], rows: list[list[str]]) -> Path:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def _dew(minute: int) -> float:
    """The synthetic outdoor dew point (F): a gentle daily swing about 62 F."""
    return 62.0 + 3.0 * math.sin(2 * math.pi * minute / (DAY * SUB))


def synth_house(
    folder: Path,
    days: int,
    *,
    extra_days: int = 2,
    weather_cut: timedelta | None = None,
    humidity: bool = False,
    dew_until: timedelta | None = None,
    price_gap: tuple[timedelta, timedelta] | None = None,
    outage: tuple[timedelta, timedelta] | None = None,
    utc: bool = False,
) -> dict[str, Path]:
    """Write the synthetic house's history, weather, prices and roles CSV/JSON.

    The house follows the Task 6 model, integrated over 1-minute sub-steps,
    under the fixed-setpoint thermostat (decided at each step start). The
    weather (every 5 minutes) and prices run `extra_days` past the history so
    the replay's 36-hour plan horizon is covered to the end; `weather_cut`
    instead ends the weather that long before the history ends.

    Options (offsets are from START):
    - `humidity`: an indoor RH sensor (role rh_in) following the humidity
      model's equation, and a dew.csv every 5 minutes up to `dew_until`
      (default: as long as the weather).
    - `price_gap`: (from, to) where the price is "unavailable".
    - `outage`: (from, to) where the indoor sensor is "unavailable" and the
      thermostat is off.
    - `utc`: every history time written in UTC ("Z"), as a History panel
      export does.
    """
    folder.mkdir(parents=True, exist_ok=True)
    steps = days * DAY
    minutes = steps * SUB
    rng = np.random.default_rng(SEED)
    process = rng.normal(0.0, NOISE / math.sqrt(SUB), minutes)
    noise_in = rng.normal(0.0, SENSOR_NOISE, minutes)
    # A separate generator, so the temperature history is the same either way.
    noise_rh = np.random.default_rng(SEED + 1).normal(0.0, 0.05, minutes)

    history: list[list[str]] = []
    t_in = 73.0
    rh = 60.0
    last_reading: float | None = None
    last_rh: float | None = None
    last_action: str | None = None
    for k in range(steps):
        step_start = START + timedelta(minutes=k * SUB)
        off = outage is not None and outage[0] <= step_start - START < outage[1]
        if t_in > COOL_AT and not off:
            action, e_cool, e_heat = "cooling", KWH, 0.0
        elif t_in < HEAT_AT and not off:
            action, e_cool, e_heat = "heating", 0.0, KWH
        else:
            action, e_cool, e_heat = "idle", 0.0, 0.0
        if action != last_action:
            history.append([ACTION, action, _iso(step_start, utc)])
            watts = "0" if action == "idle" else f"{KWH * 4000:.0f}"
            history.append([POWER, watts, _iso(step_start, utc=True)])
            last_action = action
        for m in range(k * SUB, (k + 1) * SUB):
            when = START + timedelta(minutes=m)
            if off:
                if last_reading is not None:
                    history.append([T_IN, "unavailable", _iso(when, utc)])
                    last_reading = None
            else:
                reading = round(round((t_in + noise_in[m]) / QUANTUM) * QUANTUM, 2)
                if reading != last_reading:
                    history.append([T_IN, f"{reading:.2f}", _iso(when, utc)])
                    last_reading = reading
            if humidity:
                rh_reading = round(rh + noise_rh[m], 1)
                if rh_reading != last_rh:
                    history.append([RH_IN, f"{rh_reading:.1f}", _iso(when, utc)])
                    last_rh = rh_reading
                target = rh_at(t_in, _dew(m), UNIT_F)
                rh += (TRUE_K_OUT * (target - rh) + TRUE_K_COOL * e_cool) / SUB
            t_out = _t_out(m, T_OUT_LO, T_OUT_HI)
            t_in += (
                TRUE_A * (t_out - t_in) + TRUE_G + TRUE_C_COOL * e_cool + TRUE_C_HEAT * e_heat
            ) / SUB
            t_in += process[m]
    end = START + timedelta(minutes=minutes)
    history.append([T_IN, f"{last_reading or 74.0:.2f}", _iso(end, utc)])

    weather_end = end + timedelta(days=extra_days)
    if weather_cut is not None:
        weather_end = end - weather_cut
    weather_minutes = range(0, int((weather_end - START) / timedelta(minutes=1)) + 1, 5)
    weather = [
        [_iso(START + timedelta(minutes=m)), f"{_t_out(m, T_OUT_LO, T_OUT_HI):.1f}"]
        for m in weather_minutes
    ]

    prices: list[list[str]] = []
    for d in range(days + extra_days):
        day = START + timedelta(days=d)
        prices.append([_iso(day), f"{OFF_PEAK}"])
        prices.append([_iso(day + timedelta(hours=PEAK_HOURS[0])), f"{PEAK}"])
        prices.append([_iso(day + timedelta(hours=PEAK_HOURS[1])), f"{OFF_PEAK}"])
    prices.append([_iso(end + timedelta(days=extra_days)), f"{OFF_PEAK}"])
    if price_gap is not None:
        # Listed last, so at the same time as a rate change they win.
        prices.append([_iso(START + price_gap[0]), "unavailable"])
        prices.append([_iso(START + price_gap[1]), f"{OFF_PEAK}"])

    roles = folder / "roles.json"
    entities: dict[str, Any] = dict(ROLES["entities"])  # type: ignore[arg-type]
    if humidity:
        entities[RH_IN] = "rh_in"
    roles.write_text(json.dumps({**ROLES, "entities": entities}), encoding="utf-8")
    files = {
        "history": _write(folder / "history.csv", ["entity_id", "state", "last_changed"], history),
        "weather": _write(folder / "weather.csv", ["time", "value"], weather),
        "prices": _write(folder / "prices.csv", ["time", "value"], prices),
        "roles": roles,
    }
    if humidity:
        dew_end = weather_end if dew_until is None else START + dew_until
        dew_minutes = range(0, int((dew_end - START) / timedelta(minutes=1)) + 1, 5)
        dew = [[_iso(START + timedelta(minutes=m)), f"{_dew(m):.1f}"] for m in dew_minutes]
        files["dew"] = _write(folder / "dew.csv", ["time", "value"], dew)
    return files


@pytest.fixture(scope="module")
def house(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return synth_house(tmp_path_factory.mktemp("house"), 12)


# --- the synthetic replay ---


def test_replay_synthetic(house: dict[str, Path]) -> None:
    report = replay.run_replay(
        house["history"], house["roles"], house["prices"], house["weather"], "F", tz=LOCAL
    )
    print(replay.format_report(report))

    assert report.fit_ok is True
    assert report.unit == "F"
    assert report.fit_days == 8
    assert report.held_out_days == pytest.approx(4.0)
    # Weather and prices run 2 days past the history: every held-out step is
    # simulated, in one segment.
    assert report.skipped_steps == {}
    assert report.steps_simulated == 4 * DAY
    assert report.segments == 1
    assert report.simulated_days == pytest.approx(4.0)

    assert report.minutes_outside == 0
    assert report.minutes_outside_simple_plan is None
    assert report.simulated_cost <= report.actual_cost
    assert report.actual_kwh > 0
    assert report.held_out_rmse is not None and 0 < report.held_out_rmse < 0.5
    assert report.thermal is not None
    assert report.thermal["c_cool"] < 0 < report.thermal["c_heat"]
    assert sum(report.reasons.values()) == pytest.approx(1.0)
    # Times are folded, so each kind of reason is counted once.
    assert not any(ch.isdigit() for reason in report.reasons for ch in reason)
    assert report.history_bad_rows == 0
    assert report.unknown_entity_rows == 0
    assert report.notes == []


# --- CSV parsing ---


def test_history_csv_offsets_bad_rows_and_unknown_entities(tmp_path: Path) -> None:
    path = tmp_path / "history.csv"
    path.write_text(
        "\ufeffentity_id,state,last_changed,extra\n"
        f"{T_IN},74.5,2026-07-01T12:00:00+00:00,x\n"
        f"{T_IN},74.7,2026-07-01T08:15:00-04:00\n"
        f"{T_IN},unavailable,2026-07-01T12:30:00.123Z\n"
        f"{ACTION},cooling,2026-07-01T17:45:00+05:30\n"
        f"{T_IN},75.0,2026-07-01T12:45:00\n"  # naive: no offset
        f"{T_IN},75.0,yesterday\n"
        f",75.0,2026-07-01T12:45:00Z\n"
        f"{T_IN}\n"
        "sensor.synth_other,1,2026-07-01T12:00:00Z\n"
        "sensor.synth_other,2,2026-07-01T12:05:00Z\n"
        "sensor.synth_unused,2,2026-07-01T12:05:00Z\n",
        encoding="utf-8",
    )
    raw, stats = replay.read_history(path, {T_IN, ACTION})

    noon = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    assert raw[T_IN] == [
        (noon, "74.5"),
        (noon + timedelta(minutes=15), "74.7"),
        (noon + timedelta(minutes=30, microseconds=123000), "unavailable"),
    ]
    assert raw[ACTION] == [(noon + timedelta(minutes=15), "cooling")]
    assert all(when.tzinfo is not None for series in raw.values() for when, _ in series)
    assert stats.rows == 4
    assert stats.bad_rows == 4
    assert stats.unknown_rows == 3
    assert stats.unknown_entities == {"sensor.synth_other": 2, "sensor.synth_unused": 1}


def test_history_csv_needs_its_header(tmp_path: Path) -> None:
    path = tmp_path / "history.csv"
    path.write_text(f"{T_IN},74.5,2026-07-01T12:00:00Z\n", encoding="utf-8")
    with pytest.raises(ValueError, match="entity_id,state,last_changed"):
        replay.read_history(path, {T_IN})


def test_time_value_csv(tmp_path: Path) -> None:
    path = tmp_path / "prices.csv"
    path.write_text(
        "time,value\n"
        "2026-07-01T00:00:00-04:00,0.10\n"
        "2026-07-01T18:00:00Z,unknown\n"
        "2026-07-01T14:00:00-04:00, 0.30 \n"
        "2026-07-01T14:00:00,0.30\n"  # naive
        "not a time,0.30\n"
        "2026-07-01T20:00:00Z\n",
        encoding="utf-8",
    )
    rows, bad = replay.read_series(path)
    # Sorted stably by time: of two rows at the same time the later one wins.
    assert rows == [
        (datetime(2026, 7, 1, 4, 0, tzinfo=UTC), "0.10"),
        (datetime(2026, 7, 1, 18, 0, tzinfo=UTC), "unknown"),
        (datetime(2026, 7, 1, 18, 0, tzinfo=UTC), "0.30"),
    ]
    assert bad == 3
    with pytest.raises(ValueError, match="time,value"):
        (tmp_path / "bad.csv").write_text("when,price\n", encoding="utf-8")
        replay.read_series(tmp_path / "bad.csv")


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("F", "F"),
        ("f", "F"),
        ("\N{DEGREE SIGN}F", "F"),
        ("\N{DEGREE SIGN}f", "F"),
        (" C ", "C"),
        ("c", "C"),
        ("\N{DEGREE SIGN}C", "C"),
    ],
)
def test_unit_variants(text: str, unit: str) -> None:
    assert replay.parse_unit(text) == unit


@pytest.mark.parametrize("text", ["K", "", "FF", "\N{DEGREE SIGN}", "degF"])
def test_bad_units(text: str) -> None:
    with pytest.raises(ValueError, match="unit"):
        replay.parse_unit(text)


@pytest.mark.parametrize(
    ("roles", "match"),
    [
        ({"entities": {T_IN: "t_out", ACTION: "hvac_action"}}, "--weather"),
        ({"entities": {T_IN: "t_in", ACTION: "dew_out"}}, "--dew"),
        ({"entities": {T_IN: "t_in", ACTION: "nonsense"}}, "role"),
        ({"entities": {T_IN: "t_in"}}, "hvac_action"),
        ({"entities": {ACTION: "hvac_action"}}, "t_in"),
        ({"entities": {T_IN: "t_in", ACTION: "hvac_action", POWER: "hvac_action"}}, "twice"),
        ({"entities": {T_IN: "t_in", ACTION: "hvac_action"}, "colour": 1}, "colour"),
        ({"entities": {T_IN: "t_in", ACTION: "hvac_action", POWER: "power"}}, "power_kind"),
    ],
)
def test_bad_roles(roles: dict[str, Any], match: str) -> None:
    with pytest.raises(ValueError, match=match):
        replay.load_roles(roles, "F")


def test_roles_build_resample_roles() -> None:
    roles = replay.load_roles(
        {
            "entities": {
                T_IN: "t_in",
                "sensor.synth_room_2": "t_in",
                ACTION: "hvac_action",
                POWER: "power",
                "binary_sensor.synth_motion": "occupancy",
            },
            "power_kind": "W",
            "rated_kw": 2.4,
        },
        "F",
    )
    assert roles.t_in == [T_IN, "sensor.synth_room_2"]
    assert roles.hvac_action == ACTION
    assert (roles.power, roles.power_kind, roles.rated_kw) == (POWER, "W", 2.4)
    assert roles.occupancy == ["binary_sensor.synth_motion"]
    assert roles.t_out == replay.WEATHER_KEY
    assert roles.dew_out is None


def test_settings_time_zone_and_strict_json() -> None:
    s = replay._settings({"max_temp": 77, "sleep_start": "22:30"}, replay.UNIT_F)
    assert (s.max_temp, s.sleep_start.hour, s.sleep_start.minute) == (77.0, 22, 30)
    assert replay._settings(None, replay.UNIT_C).max_temp == pytest.approx(25.6)
    with pytest.raises(ValueError, match="above"):
        replay._settings({"min_temp_awake": 80}, replay.UNIT_F)

    zone, defaulted = replay._zone("Europe/Amsterdam", None)
    assert (str(zone), defaulted) == ("Europe/Amsterdam", False)
    zone, defaulted = replay._zone(None, timedelta(hours=-5))
    assert (str(zone), defaulted) == ("UTC-05:00", True)
    with pytest.raises(ValueError, match="time zone"):
        replay._zone("Not/AZone", None)

    assert replay._json_safe({"a": [math.inf, 1.0], "b": math.nan, "c": "x"}) == {
        "a": [None, 1.0],
        "b": None,
        "c": "x",
    }


# --- coverage and failure ---


def test_a_weather_gap_is_reported_and_its_steps_skipped(tmp_path: Path) -> None:
    # 8 days: fit on 5, hold out 3. The weather ends 12 hours before the
    # history does, so a step is planned only if its 36 h horizon ends by
    # then: the last 48 hours but one step are skipped. Nothing is extrapolated.
    files = synth_house(tmp_path, 8, weather_cut=timedelta(hours=12))
    report = replay.run_replay(
        files["history"], files["roles"], files["prices"], files["weather"], "\N{DEGREE SIGN}F"
    )
    assert report.fit_ok is True
    assert report.unit == "F"
    held = 3 * DAY
    skipped = 48 * 4 - 1
    assert report.skipped_steps == {"weather": skipped}
    assert report.steps_simulated == held - skipped
    assert any("weather" in note and "skipped" in note for note in report.notes)
    assert report.minutes_outside == 0


def test_too_little_data_stops_cleanly(tmp_path: Path) -> None:
    files = synth_house(tmp_path, 2)
    report = replay.run_replay(
        files["history"], files["roles"], files["prices"], files["weather"], "F"
    )
    assert report.fit_ok is False
    assert report.message is not None and "fit" in report.message
    assert report.steps_simulated == 0
    assert "fit" in replay.format_report(report)

    result = _cli(files, "--unit", "F")
    assert result.returncode == 1
    assert "fit" in result.stdout


# --- the command line ---


def _cli(files: dict[str, Path], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--history",
            str(files["history"]),
            "--roles",
            str(files["roles"]),
            "--prices",
            str(files["prices"]),
            "--weather",
            str(files["weather"]),
            *args,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def test_cli_end_to_end_json(house: dict[str, Path]) -> None:
    result = _cli(house, "--unit", "\N{DEGREE SIGN}F", "--days", "6", "--json")
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["unit"] == "F"
    # No --tz: the earliest history row's UTC offset (not the first row in the
    # file), with a note to pass --tz. This history has a non-UTC offset; an
    # all-UTC ("Z") history would need --tz (exit 2 without it).
    assert data["tz"] == "UTC-04:00"
    assert any("--tz" in note for note in data["notes"])
    assert data["fit_ok"] is True
    assert data["fit_days"] == 4
    assert data["minutes_outside"] == 0
    assert data["simulated_cost"] <= data["actual_cost"]
    assert data["steps_simulated"] == 2 * DAY
    end = START + timedelta(days=12)
    assert datetime.fromisoformat(data["history_start"]) == end - timedelta(days=6)
    assert datetime.fromisoformat(data["history_end"]) == end


def test_cli_text_report_and_help(house: dict[str, Path]) -> None:
    result = _cli(house, "--unit", "f", "--days", "5")
    assert result.returncode == 0, result.stderr
    assert "Minutes outside comfort: 0" in result.stdout
    assert result.stdout.isascii()

    usage = subprocess.run(
        [sys.executable, str(TOOL), "--help"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert usage.returncode == 0
    assert "entity_id,state,last_changed" in usage.stdout
    assert "time,value" in usage.stdout


def test_cli_bad_input_exits_2(tmp_path: Path, house: dict[str, Path]) -> None:
    result = _cli(house, "--unit", "K")
    assert result.returncode == 2
    missing = {**house, "weather": tmp_path / "missing.csv"}
    result = _cli(missing, "--unit", "F")
    assert result.returncode == 2
    assert "missing.csv" in result.stderr


# --- fix round 1: dew and humidity, gaps and restarts ---


@pytest.fixture(scope="module")
def gappy(tmp_path_factory: pytest.TempPathFactory) -> tuple[Any, list[Any]]:
    """An 8-day house with indoor RH, a dew file that ends after 4 days and a
    2-hour price gap at the start of day 7 (held out: days 5-8).

    Returns the report and the samples the humidity model was fitted on.
    """
    files = synth_house(
        tmp_path_factory.mktemp("gappy"),
        8,
        humidity=True,
        dew_until=timedelta(days=4),
        price_gap=(timedelta(days=7), timedelta(days=7, hours=2)),
    )
    fitted: list[Any] = []
    real_fit = replay.fit_humidity

    def spy(samples: Any, now: datetime, *, unit: str) -> Any:
        fitted.extend(samples)
        return real_fit(samples, now, unit=unit)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(replay, "fit_humidity", spy)
        report = replay.run_replay(
            files["history"],
            files["roles"],
            files["prices"],
            files["weather"],
            "F",
            dew=files["dew"],
            tz=LOCAL,
        )
    return report, fitted


def test_dew_and_a_humidity_fit(gappy: tuple[Any, list[Any]]) -> None:
    report, fitted = gappy
    assert report.fit_ok is True
    assert report.humidity_fitted is True
    assert report.humidity_fit_rmse is not None and 0 < report.humidity_fit_rmse < 2.0
    assert report.dew_bad_rows == 0
    assert any(note.startswith("dew covers") for note in report.notes)
    # Past the dew file's last row (day 4) the samples have no dew point:
    # it is not carried on.
    dew_end = START + timedelta(days=4)
    assert len(fitted) == 5 * DAY
    for s in fitted:
        assert (s.dew_out is None) == (s.t >= dew_end)
        assert s.rh_in is not None


def test_a_price_gap_skips_its_horizon_and_restarts(gappy: tuple[Any, list[Any]]) -> None:
    report, _ = gappy
    # Price steps 672-679 are unknown: every step whose 36 h horizon holds
    # one (529-679) is skipped, then the simulation restarts from the real
    # temperature: two segments.
    assert report.fit_days == 5
    assert report.skipped_steps == {"prices": 151}
    assert report.steps_simulated == 3 * DAY - 151
    assert report.segments == 2
    assert report.minutes_outside == 0
    assert any("151 held-out steps skipped: prices" in note for note in report.notes)


def test_a_restart_outside_comfort_is_noted(tmp_path: Path) -> None:
    # 7 days (fit 4, hold out 3). On day 5 the sensor is unavailable and the
    # thermostat off from 12:00 to 16:00: the house heats past 78 F. The
    # sensor's last value is carried 30 minutes, so 14 steps have no sample;
    # the simulation restarts at 16:00 from the real, too warm, temperature.
    files = synth_house(
        tmp_path, 7, outage=(timedelta(days=5, hours=12), timedelta(days=5, hours=16))
    )
    report = replay.run_replay(
        files["history"], files["roles"], files["prices"], files["weather"], "F", tz=LOCAL
    )
    assert report.skipped_steps == {"history": 14}
    assert report.segments == 2
    restart = (START + timedelta(days=5, hours=16)).isoformat()
    outside = f"the segment from {restart} starts outside comfort"
    assert any(note.startswith(outside) for note in report.notes)
    assert any("14 held-out steps skipped: no history sample" in note for note in report.notes)
    # The real temperature it restarts from counts until the plan recovers.
    assert report.minutes_outside > 0


# --- fix round 1: thermostat options ---


class _Stop(Exception):
    pass


@pytest.mark.parametrize(
    ("unit", "kwargs", "supports_range", "gap"),
    [
        ("F", {}, True, 2.0),
        ("C", {}, True, 1.1),
        ("F", {"min_gap": 3.0}, True, 3.0),
        ("F", {"single_setpoint": True}, False, 2.0),
    ],
    ids=["default-f", "default-c", "min-gap", "single-setpoint"],
)
def test_thermostat_options_reach_the_planner(
    house: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
    unit: str,
    kwargs: dict[str, Any],
    supports_range: bool,
    gap: float,
) -> None:
    seen: list[Any] = []

    def first_plan(inp: Any) -> Any:
        seen.append(inp)
        raise _Stop

    monkeypatch.setattr(replay, "plan_zone", first_plan)
    with pytest.raises(_Stop):
        replay.run_replay(
            house["history"], house["roles"], house["prices"], house["weather"], unit, **kwargs
        )
    (inp,) = seen
    assert (inp.supports_range, inp.min_gap) == (supports_range, gap)


def test_thermostat_options_on_the_command_line() -> None:
    base = ["--history", "h", "--roles", "r", "--prices", "p", "--weather", "w", "--unit", "F"]
    args = replay.build_parser().parse_args(base)
    assert (args.single_setpoint, args.min_gap) == (False, None)
    args = replay.build_parser().parse_args([*base, "--single-setpoint", "--min-gap", "3.5"])
    assert (args.single_setpoint, args.min_gap) == (True, 3.5)
    with pytest.raises(SystemExit) as exc:
        replay.build_parser().parse_args([*base, "--min-gap", "-1"])
    assert exc.value.code == 2
    help_text = replay.build_parser().format_help()
    assert "--single-setpoint" in help_text and "--min-gap" in help_text


@pytest.mark.parametrize("gap", [-0.5, 10.0, math.nan, True])
def test_a_bad_min_gap_is_refused(house: dict[str, Path], gap: Any) -> None:
    with pytest.raises(ValueError, match="min_gap"):
        replay.run_replay(
            house["history"], house["roles"], house["prices"], house["weather"], "F", min_gap=gap
        )


# --- fix round 1: time zone ---


def test_a_utc_history_needs_tz(tmp_path: Path) -> None:
    files = synth_house(tmp_path, 2, utc=True)
    args = (files["history"], files["roles"], files["prices"], files["weather"], "F")
    with pytest.raises(ValueError, match="--tz"):
        replay.run_replay(*args)
    report = replay.run_replay(*args, tz="UTC")
    assert report.tz == "UTC"
    assert not any("--tz" in note for note in report.notes)

    result = _cli(files, "--unit", "F")
    assert result.returncode == 2
    assert "--tz" in result.stderr


def test_the_default_zone_is_the_earliest_rows_offset(tmp_path: Path) -> None:
    path = tmp_path / "history.csv"
    path.write_text(
        "entity_id,state,last_changed\n"
        f"{T_IN},74.5,2026-07-01T12:00:00-05:00\n"  # 17:00 UTC, first in the file
        f"{T_IN},74.0,2026-07-01T12:00:00+02:00\n"  # 10:00 UTC, the earliest
        f"{ACTION},idle,2026-07-01T10:00:00Z\n",  # also 10:00 UTC, later in the file
        encoding="utf-8",
    )
    _, stats = replay.read_history(path, {T_IN, ACTION})
    assert stats.earliest_offset == timedelta(hours=2)
    zone, defaulted = replay._zone(None, stats.earliest_offset)
    assert (str(zone), defaulted) == ("UTC+02:00", True)


# --- fix round 1: constants shared with the integration ---


def test_constants_match_the_integration() -> None:
    pytest.importorskip("homeassistant")
    from custom_components.comfort_optimizer.const import DEFAULT_MIN_GAP_F
    from custom_components.comfort_optimizer.inputs import HORIZON_STEPS

    assert replay.HORIZON_STEPS == HORIZON_STEPS
    assert replay.DEFAULT_MIN_GAP_F == DEFAULT_MIN_GAP_F


# --- Task 19b fix round 1 ---


def test_examples_use_a_neutral_time_zone(tmp_path: Path) -> None:
    help_text = replay.build_parser().format_help()
    files = synth_house(tmp_path, 2, utc=True)
    args = (files["history"], files["roles"], files["prices"], files["weather"], "F")
    with pytest.raises(ValueError) as err:
        replay.run_replay(*args)
    for text in (replay.__doc__ or "", help_text, str(err.value)):
        assert "America/" not in text
    assert "Europe/Amsterdam" in replay.__doc__
    assert "Europe/Amsterdam" in help_text
    assert "Europe/Amsterdam" in str(err.value)


def test_cross_check_reports_both_plans(house: dict[str, Path]) -> None:
    # The last 6 days only: every held-out step is planned twice.
    report = replay.run_replay(
        house["history"],
        house["roles"],
        house["prices"],
        house["weather"],
        "F",
        days=6,
        tz=LOCAL,
        cross_check=True,
    )
    assert report.steps_simulated > 0
    assert report.minutes_outside == 0
    assert report.minutes_outside_simple_plan >= 0
    assert "planned without stored heat" in replay.format_report(report)

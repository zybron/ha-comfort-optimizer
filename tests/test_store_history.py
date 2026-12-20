"""Tests for the stores (store.py) and recorder seeding (history.py)."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder import history as recorder_history
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.recorder.common import async_wait_recording_done
from sqlalchemy.exc import OperationalError

from custom_components.comfort_optimizer import store as store_module
from custom_components.comfort_optimizer.const import (
    CONF_CLIMATE,
    CONF_DEHUM_POWER_SENSOR,
    CONF_DEHUM_RATED_W,
    CONF_DEHUMIDIFIER,
    CONF_HUMIDITY_SENSORS,
    CONF_NAME,
    CONF_OCCUPANCY_SENSORS,
    CONF_OUTDOOR_HUMIDITY,
    CONF_OUTDOOR_TEMP,
    CONF_POWER_SENSOR,
    CONF_RATED_KW,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSORS,
    CONF_UNIT,
    CONF_WEATHER,
    DOMAIN,
    SUBENTRY_ZONE,
)
from custom_components.comfort_optimizer.core.psychro import dew_point
from custom_components.comfort_optimizer.core.samples import ResampleRoles, resample
from custom_components.comfort_optimizer.core.types import (
    HumidityParams,
    Sample,
    ThermalParams,
)
from custom_components.comfort_optimizer.core.validation import UNIT_C, UNIT_F
from custom_components.comfort_optimizer.history import (
    _extend_changes,
    _join_chunk,
    async_seed_samples,
)
from custom_components.comfort_optimizer.store import (
    HomeStore,
    ZoneStore,
    async_remove_home_stores,
    async_remove_zone_stores,
)

ENTRY_ID = "entry_test"
ZONE_ID = "zone_a"
ZONE_KEY = f"{DOMAIN}.{ENTRY_ID}.{ZONE_ID}"
SAMPLES_KEY = f"{ZONE_KEY}.samples"
HOME_KEY = f"{DOMAIN}.{ENTRY_ID}.home"

THERMAL = ThermalParams(
    a=0.02,
    g=0.01,
    c_cool=-0.8,
    c_heat=0.9,
    max_cool_kwh=0.75,
    max_heat_kwh=1.0,
    rmse=0.4,
    n_samples=500,
    low_confidence=False,
    # Stored as UTC; read back as the same instant.
    fitted_at=datetime(2026, 6, 1, 3, 30, tzinfo=ZoneInfo("America/New_York")),
)
HUMIDITY = HumidityParams(k_out=0.05, k_cool=-2.0, k_dehum=0.0, rmse=None, n_samples=400)
STATE = {
    "pause_until": "2026-06-01T15:00:00+00:00",
    "occupancy": True,
    "shadow": False,
    "last_written": {"low": 70.0, "high": 76.0},
    "model_low_conf_reason": None,
}


def sample(t: datetime, **changes: Any) -> Sample:
    values: dict[str, Any] = {
        "t": t,
        "t_in": 74.5,
        "t_out": 88.0,
        "e_cool": 0.5,
        "e_heat": 0.0,
        "rh_in": 52.5,
        "dew_out": None,
        "e_dehum": 0.0,
        "occupied": None,
    }
    values.update(changes)
    return Sample(**values)


async def flush_delayed_saves(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
    await hass.async_block_till_done()


def warnings_from(caplog: pytest.LogCaptureFixture, module: str) -> list[str]:
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING
        and r.name == f"custom_components.comfort_optimizer.{module}"
    ]


# --- ZoneStore ---


async def test_zone_store_round_trip(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    now = dt_util.utcnow()
    samples = [
        sample(now - timedelta(days=1)),
        sample(
            now - timedelta(minutes=15),
            rh_in=None,
            dew_out=61.25,
            e_cool=0.0,
            e_heat=0.3,
            e_dehum=0.1,
            occupied=True,
        ),
        sample(now, occupied=False),
    ]
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    assert await store.async_load() == ([], None, None, {})

    await store.async_save_samples(samples)
    await store.async_save_models(THERMAL, HUMIDITY)
    await store.async_save_state(STATE)

    # Models and state are written at once; samples after the save delay.
    assert hass_storage[ZONE_KEY]["version"] == 1
    assert SAMPLES_KEY not in hass_storage
    await flush_delayed_saves(hass)
    stored = hass_storage[SAMPLES_KEY]
    assert stored["version"] == 1
    # Compact rows: ISO time plus the fields in a fixed order.
    assert stored["data"]["samples"][1] == [
        (now - timedelta(minutes=15)).isoformat(),
        74.5,
        88.0,
        0.0,
        0.3,
        None,
        61.25,
        0.1,
        True,
    ]

    loaded = await ZoneStore(hass, ENTRY_ID, ZONE_ID).async_load()

    assert loaded == (samples, THERMAL, HUMIDITY, STATE)
    assert loaded[1] is not None
    assert loaded[1].fitted_at.tzinfo is UTC
    assert loaded[0][0].t.tzinfo is UTC


async def test_zone_store_models_and_state_kept_apart(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await store.async_load()
    await store.async_save_models(THERMAL, None)
    await store.async_save_state(STATE)
    await store.async_save_state({"shadow": True})

    loaded = await ZoneStore(hass, ENTRY_ID, ZONE_ID).async_load()

    assert loaded == ([], THERMAL, None, {"shadow": True})


@pytest.mark.parametrize("save", ["models", "state"])
async def test_zone_store_save_before_load_raises(
    hass: HomeAssistant, hass_storage: dict[str, Any], save: str
) -> None:
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)

    with pytest.raises(RuntimeError, match="async_load must be called before saving"):
        if save == "models":
            await store.async_save_models(THERMAL, HUMIDITY)
        else:
            await store.async_save_state(STATE)

    assert ZONE_KEY not in hass_storage


async def test_zone_store_prunes_samples_older_than_120_days(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    now = dt_util.utcnow()
    kept = [sample(now - timedelta(days=119)), sample(now - timedelta(hours=1))]
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await store.async_save_samples([sample(now - timedelta(days=121)), *kept])
    await flush_delayed_saves(hass)

    samples, *_ = await ZoneStore(hass, ENTRY_ID, ZONE_ID).async_load()

    assert samples == kept


GOOD_ROW = ["2026-06-01T12:00:00+00:00", 74.5, 88.0, 0.5, 0.0, 52.5, None, 0.0, None]
GOOD_THERMAL = {
    "a": 0.02,
    "g": 0.01,
    "c_cool": -0.8,
    "c_heat": 0.9,
    "max_cool_kwh": 0.75,
    "max_heat_kwh": 1.0,
    "rmse": 0.4,
    "n_samples": 500,
    "low_confidence": False,
    "fitted_at": "2026-06-01T07:30:00+00:00",
}


@pytest.mark.parametrize(
    "envelope",
    [
        {"version": 1, "data": []},
        {"version": 1, "data": {}},
        {"version": 1, "data": {"samples": "x"}},
        {"version": 1, "data": {"samples": [GOOD_ROW[:-1]]}},
        {"version": 1, "data": {"samples": [["not a time", *GOOD_ROW[1:]]]}},
        # A naive time.
        {"version": 1, "data": {"samples": [["2026-06-01T12:00:00", *GOOD_ROW[1:]]]}},
        {"version": 1, "data": {"samples": [[GOOD_ROW[0], "x", *GOOD_ROW[2:]]]}},
        {"version": 1, "data": {"samples": [[*GOOD_ROW[:-1], "on"]]}},
        {"version": 2, "data": {"samples": [GOOD_ROW]}},
    ],
)
async def test_corrupt_samples_file_gives_no_samples(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    envelope: dict[str, Any],
) -> None:
    hass_storage[SAMPLES_KEY] = {"key": SAMPLES_KEY, **envelope}
    hass_storage[ZONE_KEY] = {
        "version": 1,
        "key": ZONE_KEY,
        "data": {"thermal": GOOD_THERMAL, "humidity": None, "state": {"shadow": True}},
    }

    samples, thermal, humidity, state = await ZoneStore(
        hass, ENTRY_ID, ZONE_ID
    ).async_load()

    assert samples == []
    # The other file is unaffected.
    assert thermal is not None
    assert thermal.fitted_at == datetime(2026, 6, 1, 7, 30, tzinfo=UTC)
    assert humidity is None
    assert state == {"shadow": True}
    assert len(warnings_from(caplog, "store")) == 1


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"thermal": None, "humidity": None},
        {"thermal": None, "humidity": None, "state": []},
        {"thermal": {**GOOD_THERMAL, "a": "x"}, "humidity": None, "state": {}},
        {"thermal": {**GOOD_THERMAL, "a": float("inf")}, "humidity": None, "state": {}},
        {"thermal": {**GOOD_THERMAL, "n_samples": 1.5}, "humidity": None, "state": {}},
        {"thermal": {**GOOD_THERMAL, "low_confidence": 1}, "humidity": None, "state": {}},
        {
            "thermal": {**GOOD_THERMAL, "fitted_at": "2026-06-01T07:30:00"},
            "humidity": None,
            "state": {},
        },
        {
            "thermal": {k: v for k, v in GOOD_THERMAL.items() if k != "rmse"},
            "humidity": None,
            "state": {},
        },
        {"thermal": {**GOOD_THERMAL, "extra": 1}, "humidity": None, "state": {}},
        {"thermal": None, "humidity": {"k_out": 0.1}, "state": {}},
    ],
)
async def test_corrupt_zone_file_gives_defaults(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    data: Any,
) -> None:
    hass_storage[ZONE_KEY] = {"version": 1, "key": ZONE_KEY, "data": data}
    hass_storage[SAMPLES_KEY] = {
        "version": 1,
        "key": SAMPLES_KEY,
        "data": {"samples": [GOOD_ROW]},
    }

    samples, thermal, humidity, state = await ZoneStore(
        hass, ENTRY_ID, ZONE_ID
    ).async_load()

    assert (thermal, humidity, state) == (None, None, {})
    assert [s.t for s in samples] == [datetime(2026, 6, 1, 12, tzinfo=UTC)]
    assert len(warnings_from(caplog, "store")) == 1


# --- HomeStore ---


async def test_home_store_round_trip(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    data = {
        "windows": {"state": "open", "prev_mode": "cool"},
        "comfort_minutes": {"today": 12, "month": 340},
        "cost_today": 1.25,
        "enabled": True,
    }
    store = HomeStore(hass, ENTRY_ID)
    assert await store.async_load() == {}

    await store.async_save(data)

    assert hass_storage[HOME_KEY]["version"] == 1
    assert await HomeStore(hass, ENTRY_ID).async_load() == data


@pytest.mark.parametrize(
    "envelope",
    [
        {"version": 1, "data": []},
        {"version": 1, "data": "x"},
        {"version": 2, "data": {"enabled": True}},
    ],
)
async def test_corrupt_home_file_gives_empty_dict(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    envelope: dict[str, Any],
) -> None:
    hass_storage[HOME_KEY] = {"key": HOME_KEY, **envelope}

    assert await HomeStore(hass, ENTRY_ID).async_load() == {}
    assert len(warnings_from(caplog, "store")) == 1


# --- Removal ---


async def save_zone(hass: HomeAssistant, zone_id: str) -> None:
    store = ZoneStore(hass, ENTRY_ID, zone_id)
    await store.async_load()
    await store.async_save_samples([sample(dt_util.utcnow())])
    await store.async_save_state(STATE)


async def test_remove_zone_stores(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await save_zone(hass, ZONE_ID)
    await save_zone(hass, "zone_b")
    await flush_delayed_saves(hass)
    assert {ZONE_KEY, SAMPLES_KEY} <= hass_storage.keys()

    await async_remove_zone_stores(hass, ENTRY_ID, ZONE_ID)

    assert ZONE_KEY not in hass_storage
    assert SAMPLES_KEY not in hass_storage
    other = f"{DOMAIN}.{ENTRY_ID}.zone_b"
    assert {other, f"{other}.samples"} <= hass_storage.keys()


async def test_zone_store_remove_cancels_pending_samples_save(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await store.async_load()
    await store.async_save_state(STATE)
    await store.async_save_samples([sample(dt_util.utcnow())])  # due in 60 s
    assert ZONE_KEY in hass_storage

    await store.async_remove()
    await flush_delayed_saves(hass)

    assert ZONE_KEY not in hass_storage
    assert SAMPLES_KEY not in hass_storage


async def test_zone_store_flush_saves_now_and_cancels_the_delayed_save(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await store.async_load()
    first, newest = sample(dt_util.utcnow() - timedelta(minutes=15)), sample(dt_util.utcnow())
    await store.async_save_samples([first, newest])  # due in 60 s
    assert SAMPLES_KEY not in hass_storage

    await store.async_flush()

    rows = hass_storage[SAMPLES_KEY]["data"]["samples"]
    assert [row[0] for row in rows] == [first.t.isoformat(), newest.t.isoformat()]
    hass_storage[SAMPLES_KEY]["data"] = "untouched"
    await flush_delayed_saves(hass)
    assert hass_storage[SAMPLES_KEY]["data"] == "untouched"  # the delayed save is gone
    await store.async_flush()  # nothing pending: no write
    assert hass_storage[SAMPLES_KEY]["data"] == "untouched"


async def test_removing_a_live_zones_stores_cancels_its_pending_save(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    store = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await store.async_load()
    await store.async_save_state(STATE)
    await store.async_save_samples([sample(dt_util.utcnow())])  # due in 60 s

    await async_remove_zone_stores(hass, ENTRY_ID, ZONE_ID)
    await flush_delayed_saves(hass)

    assert ZONE_KEY not in hass_storage
    assert SAMPLES_KEY not in hass_storage


async def test_removing_the_home_stores_cancels_their_pending_saves(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    zone = ZoneStore(hass, ENTRY_ID, ZONE_ID)
    await zone.async_load()
    await zone.async_save_samples([sample(dt_util.utcnow())])
    home = HomeStore(hass, ENTRY_ID)
    home.async_delay_save({"enabled": True})

    await async_remove_home_stores(hass, ENTRY_ID, [ZONE_ID])
    await flush_delayed_saves(hass)

    assert not [key for key in hass_storage if key.startswith(f"{DOMAIN}.{ENTRY_ID}")]


async def test_remove_home_stores(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await save_zone(hass, ZONE_ID)
    await save_zone(hass, "zone_b")
    await HomeStore(hass, ENTRY_ID).async_save({"enabled": True})
    await flush_delayed_saves(hass)
    hass_storage["unrelated"] = {"version": 1, "key": "unrelated", "data": {}}

    await async_remove_home_stores(hass, ENTRY_ID, [ZONE_ID, "zone_b"])

    assert set(hass_storage) == {"unrelated"}


async def test_removing_entry_removes_its_stores(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        data={CONF_UNIT: UNIT_C},
        options={CONF_WEATHER: "weather.test"},
        subentries_data=[
            ConfigSubentryData(
                data={CONF_NAME: "Main"},
                subentry_type=SUBENTRY_ZONE,
                title="Main",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    (zone_id,) = entry.subentries
    zone = ZoneStore(hass, entry.entry_id, zone_id)
    await zone.async_load()
    await zone.async_save_samples([sample(dt_util.utcnow())])
    await zone.async_save_state(STATE)
    await HomeStore(hass, entry.entry_id).async_save({"enabled": True})
    await flush_delayed_saves(hass)
    assert len(hass_storage) == 3
    hass_storage["unrelated"] = {"version": 1, "key": "unrelated", "data": {}}

    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()

    assert set(hass_storage) == {"unrelated"}


# --- Seeding from the recorder ---

T0 = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
CLIMATE = "climate.test"
WEATHER = "weather.test"
POWER = "sensor.test_power"


def home_cfg(**changes: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        CONF_UNIT: UNIT_F,
        CONF_WEATHER: WEATHER,
        CONF_OUTDOOR_TEMP: None,
        CONF_OUTDOOR_HUMIDITY: None,
    }
    cfg.update(changes)
    return cfg


def zone_cfg(**changes: Any) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        CONF_NAME: "Main",
        CONF_CLIMATE: CLIMATE,
        CONF_TEMP_SENSORS: [],
        CONF_HUMIDITY_SENSORS: [],
        CONF_POWER_SENSOR: None,
        CONF_RATED_KW: None,
        CONF_DEHUMIDIFIER: None,
        CONF_DEHUM_POWER_SENSOR: None,
        CONF_DEHUM_RATED_W: None,
        CONF_OCCUPANCY_SENSORS: [],
    }
    cfg.update(changes)
    return cfg


def climate_attrs(temp: float, action: str, **extra: Any) -> dict[str, Any]:
    return {"current_temperature": temp, "hvac_action": action, **extra}


def weather_attrs(temp: float, unit: str = UNIT_F, **extra: Any) -> dict[str, Any]:
    return {"temperature": temp, "temperature_unit": unit, **extra}


async def record(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    when: datetime,
    states: dict[str, tuple[str, dict[str, Any] | None]],
) -> None:
    """Set states at a past time (the recorder stores them with that time)."""
    freezer.move_to(when)
    for entity_id, (state, attributes) in states.items():
        hass.states.async_set(entity_id, state, attributes)
    await hass.async_block_till_done()


async def seed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    home: dict[str, Any],
    zone: dict[str, Any],
    days: int = 1,
    now: datetime = T0,
) -> list[Sample]:
    await async_wait_recording_done(hass)
    freezer.move_to(now)
    return await async_seed_samples(hass, home, zone, days)


async def test_seed_power_sensor_gives_e_cool(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=2),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling", current_humidity=50)),
            WEATHER: ("sunny", weather_attrs(90, humidity=60, dew_point=70)),
            POWER: ("2000", {"unit_of_measurement": "W"}),
        },
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(74, "idle", current_humidity=48)),
            POWER: ("0", {"unit_of_measurement": "W"}),
        },
    )

    # "now" mid-step: the window ends at the last step boundary.
    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(power_sensor=POWER),
        now=T0 + timedelta(minutes=7),
    )

    assert [s.t for s in samples] == [
        T0 - timedelta(hours=2) + i * timedelta(minutes=15) for i in range(8)
    ]
    cooling, idle = samples[:4], samples[4:]
    for s in cooling:
        # 2000 W for 15 minutes.
        assert s.e_cool == pytest.approx(0.5)
        assert (s.t_in, s.rh_in) == (75, 50)
    for s in idle:
        assert s.e_cool == 0
        assert (s.t_in, s.rh_in) == (74, 48)
    for s in samples:
        # The weather entity is the outdoor fallback, its dew point used as is.
        assert (s.t_out, s.dew_out) == (90, 70)
        assert (s.e_heat, s.e_dehum, s.occupied) == (0, 0, None)


async def test_seed_converts_temperatures_to_home_unit(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            # No current_humidity: rh_in has no source.
            CLIMATE: ("cool", climate_attrs(70, "cooling")),
            "sensor.test_temp_c": ("25", {"unit_of_measurement": UNIT_C}),
            # The weather entity reports in its own temperature_unit.
            WEATHER: ("sunny", weather_attrs(30, UNIT_C, humidity=60, dew_point=20)),
        },
    )

    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(temp_sensors=["sensor.test_temp_c"], rated_kw=3.0),
    )

    assert len(samples) == 4
    for s in samples:
        assert s.t_in == pytest.approx(77)
        assert s.t_out == pytest.approx(86)
        assert s.dew_out == pytest.approx(68)
        assert s.rh_in is None
        # No power sensor: the rated power while cooling.
        assert s.e_cool == pytest.approx(0.75)


async def test_seed_climate_attributes_are_in_system_unit(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = METRIC_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("heat", climate_attrs(20, "heating")),
            "sensor.test_temp_plain": ("68", None),  # no unit: home unit assumed
            WEATHER: ("sunny", weather_attrs(10, UNIT_C)),
        },
    )

    samples = await seed(hass, freezer, home_cfg(), zone_cfg())
    with_sensor = await seed(
        hass, freezer, home_cfg(), zone_cfg(temp_sensors=["sensor.test_temp_plain"])
    )

    assert len(samples) == 4
    for s in samples:
        assert s.t_in == pytest.approx(68)
        assert s.t_out == pytest.approx(50)
        # The weather entity has no humidity or dew point.
        assert s.dew_out is None
    assert [s.t_in for s in with_sensor] == [68] * 4


async def test_seed_outdoor_sensors_and_roles(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling", current_humidity=40)),
            # The weather's dew point is not used next to local outdoor sensors.
            WEATHER: ("sunny", weather_attrs(90, humidity=90, dew_point=70)),
            "sensor.test_out_t": ("50", {"unit_of_measurement": UNIT_F}),
            "sensor.test_out_rh": ("40", {"unit_of_measurement": "%"}),
            "sensor.test_rh": ("55", {"unit_of_measurement": "%"}),
            # A unit that is not power or energy: the power sensor is ignored.
            POWER: ("12", {"unit_of_measurement": "A"}),
            "humidifier.test_dehum": ("on", None),
            "binary_sensor.test_motion": ("on", None),
        },
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(minutes=30),
        {"binary_sensor.test_motion": ("off", None)},
    )

    samples = await seed(
        hass,
        freezer,
        home_cfg(outdoor_temp="sensor.test_out_t", outdoor_humidity="sensor.test_out_rh"),
        zone_cfg(
            humidity_sensors=["sensor.test_rh"],
            power_sensor=POWER,
            rated_kw=2.0,
            dehumidifier="humidifier.test_dehum",
            dehum_rated_w=400,
            occupancy_sensors=["binary_sensor.test_motion"],
        ),
    )

    assert len(samples) == 4
    for s in samples:
        assert s.t_out == 50
        assert s.dew_out == pytest.approx(dew_point(50, 40, UNIT_F))
        assert s.rh_in == 55
        assert s.e_cool == pytest.approx(0.5)
        assert s.e_dehum == pytest.approx(0.1)
    assert [s.occupied for s in samples] == [True, True, False, False]


async def test_seed_includes_the_state_before_the_window(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(days=3),
        {
            CLIMATE: ("cool", climate_attrs(75, "idle")),
            WEATHER: ("sunny", weather_attrs(80)),
        },
    )

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(), days=1)

    assert len(samples) == 96
    assert samples[0].t == T0 - timedelta(days=1)


async def test_seed_reads_history_in_chunks(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    boundary = T0 - timedelta(days=10)  # the second 10-day chunk of 20 days starts here
    await record(
        hass,
        freezer,
        T0 - timedelta(days=15),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
            POWER: ("1000", {"unit_of_measurement": "W"}),
        },
    )
    await record(hass, freezer, boundary, {POWER: ("3000", {"unit_of_measurement": "W"})})

    with patch.object(
        recorder_history,
        "get_significant_states",
        wraps=recorder_history.get_significant_states,
    ) as query:
        samples = await seed(
            hass, freezer, home_cfg(), zone_cfg(power_sensor=POWER), days=20
        )

    assert len(samples) == 15 * 96
    assert all(s.t_in == 75 and s.t_out == 90 for s in samples)
    before = [s.e_cool for s in samples if s.t < boundary]
    after = [s.e_cool for s in samples if s.t >= boundary]
    assert before == pytest.approx([0.25] * (5 * 96))
    assert after == pytest.approx([0.75] * (10 * 96))

    calls = [c.kwargs | {"entity_ids": c.args[3]} for c in query.call_args_list]
    assert len(calls) == 4  # two chunks, a state query and an attribute query each
    for call in calls:
        assert call["significant_changes_only"] is False
        if call["no_attributes"]:
            assert call["entity_ids"] == [POWER]
        else:
            assert sorted(call["entity_ids"]) == [CLIMATE, WEATHER]
    assert [c["include_start_time_state"] for c in calls] == [True, True, False, False]


async def test_seed_without_recorder(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set(CLIMATE, "cool", climate_attrs(75, "cooling"))
    hass.states.async_set(WEATHER, "sunny", weather_attrs(90))

    assert await async_seed_samples(hass, home_cfg(), zone_cfg()) == []
    assert len(warnings_from(caplog, "history")) == 1


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT", {}, Exception("disk I/O error")),
        RuntimeError("no session"),
        ValueError("anything else"),
    ],
)
async def test_seed_recorder_read_error(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
) -> None:
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
        },
    )

    with patch.object(recorder_history, "get_significant_states", side_effect=error):
        samples = await seed(hass, freezer, home_cfg(), zone_cfg())

    assert samples == []
    (warning,) = warnings_from(caplog, "history")
    assert str(error) in warning


@pytest.mark.parametrize(
    ("unit", "reading", "expected"),
    [
        ("kW", "0.4", 0.1),  # 400 W for 15 minutes
        ("W", "200", 0.05),
        # Not a power unit: the sensor is ignored, the rated power of the
        # running dehumidifier (400 W) is used.
        ("A", "5", 0.1),
        (None, "5", 0.1),
    ],
)
async def test_seed_dehumidifier_power_units(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    unit: str | None,
    reading: str,
    expected: float,
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            "humidifier.test_dehum": ("on", None),
            "sensor.test_dehum_power": (
                reading,
                {"unit_of_measurement": unit} if unit else None,
            ),
        },
    )

    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(
            dehumidifier="humidifier.test_dehum",
            dehum_power_sensor="sensor.test_dehum_power",
            dehum_rated_w=400,
        ),
    )

    assert len(samples) == 4
    assert [s.e_dehum for s in samples] == pytest.approx([expected] * 4)


@pytest.mark.parametrize(
    ("combine", "expected"),
    [
        ("min", [70, 70, 77, 80]),
        ("max", [70, 77, 80, 80]),
        # Mean averages the keys in resample, which fills a gap for 30 minutes.
        ("mean", [70, 73.5, 78.5, 78.5]),
    ],
)
async def test_seed_temp_combine(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    combine: str,
    expected: list[float],
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    f_sensor, c_sensor = "sensor.test_temp_f", "sensor.test_temp_c"
    # The C sensor ends unavailable: its unit then comes from the registry.
    er.async_get(hass).async_get_or_create(
        "sensor", "test", "temp_c", suggested_object_id="test_temp_c", unit_of_measurement=UNIT_C
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(minutes=60),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            f_sensor: ("70", {"unit_of_measurement": UNIT_F}),
            c_sensor: ("unavailable", {"unit_of_measurement": UNIT_C}),
        },
    )
    # Converted before combining: 25 C is 77 F.
    await record(
        hass,
        freezer,
        T0 - timedelta(minutes=45),
        {c_sensor: ("25", {"unit_of_measurement": UNIT_C})},
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(minutes=30),
        {f_sensor: ("80", {"unit_of_measurement": UNIT_F})},
    )
    # Unavailable values are left out.
    await record(
        hass,
        freezer,
        T0 - timedelta(minutes=15),
        {c_sensor: ("unavailable", {"unit_of_measurement": UNIT_C})},
    )

    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(temp_sensors=[f_sensor, c_sensor], **{CONF_TEMP_COMBINE: combine}),
    )

    assert [s.t for s in samples] == [
        T0 - timedelta(minutes=60) + i * timedelta(minutes=15) for i in range(4)
    ]
    assert [s.t_in for s in samples] == pytest.approx(expected)


async def test_seed_temp_combine_with_no_numeric_value(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    sensors = {"sensor.test_t1": "70", "sensor.test_t2": "72"}
    # Both end unavailable: their unit then comes from the registry.
    for entity_id in sensors:
        object_id = entity_id.removeprefix("sensor.")
        er.async_get(hass).async_get_or_create(
            "sensor", "test", object_id, suggested_object_id=object_id, unit_of_measurement=UNIT_F
        )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=2),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            **{e: (v, {"unit_of_measurement": UNIT_F}) for e, v in sensors.items()},
        },
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {e: ("unavailable", None) for e in sensors},
    )

    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(temp_sensors=list(sensors), **{CONF_TEMP_COMBINE: "max"}),
    )

    # 72 for the first hour, carried 30 minutes into the gap, then no t_in.
    assert [s.t_in for s in samples] == [72] * 6
    assert samples[-1].t == T0 - timedelta(minutes=45)


@pytest.mark.parametrize(
    ("unit", "readings"),
    [
        ("kW", ["2", "2", "2", "0"]),
        # Meters: the energy used in a step is the difference across it.
        ("Wh", ["1000", "1500", "2000", "2500"]),
        ("kWh", ["1.0", "1.5", "2.0", "2.5"]),
    ],
)
async def test_seed_power_kinds(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    unit: str,
    readings: list[str],
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
        },
    )
    for i, reading in enumerate(readings):
        await record(
            hass,
            freezer,
            T0 - timedelta(hours=1) + i * timedelta(minutes=15),
            {POWER: (reading, {"unit_of_measurement": unit})},
        )

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(power_sensor=POWER, rated_kw=9.0))

    assert [s.e_cool for s in samples] == pytest.approx([0.5, 0.5, 0.5, 0])


async def test_seed_registry_unit_of_a_sensor_without_state(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = er.async_get(hass).async_get_or_create(
        "sensor", "test", "reg_c", suggested_object_id="test_reg_c", unit_of_measurement=UNIT_C
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            entry.entity_id: ("25", {"unit_of_measurement": UNIT_C}),
        },
    )
    # At startup the sensor may have no state yet; its registry unit is used.
    freezer.move_to(T0)
    hass.states.async_remove(entry.entity_id)

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(temp_sensors=[entry.entity_id]))

    assert [s.t_in for s in samples] == pytest.approx([77] * 4)


@pytest.mark.parametrize(
    ("missing", "home", "zone"),
    [
        # No state and not in the registry.
        ("sensor.test_missing", {}, {CONF_TEMP_SENSORS: ["sensor.test_missing"]}),
        # In the registry, but without a unit.
        ("sensor.test_reg_none", {}, {CONF_TEMP_SENSORS: ["sensor.test_reg_none"]}),
        ("sensor.test_missing", {CONF_OUTDOOR_TEMP: "sensor.test_missing"}, {}),
        ("sensor.test_missing", {}, {CONF_POWER_SENSOR: "sensor.test_missing"}),
        (
            "sensor.test_missing",
            {},
            {
                CONF_DEHUMIDIFIER: "humidifier.test_dehum",
                CONF_DEHUM_POWER_SENSOR: "sensor.test_missing",
            },
        ),
        # Needed for its current_humidity (no humidity sensors).
        ("climate.test_missing", {}, {CONF_CLIMATE: "climate.test_missing"}),
        # Needed for its temperature_unit (no outdoor temperature sensor).
        ("weather.test_missing", {CONF_WEATHER: "weather.test_missing"}, {}),
    ],
)
async def test_seed_skipped_while_an_entity_is_not_known(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    missing: str,
    home: dict[str, Any],
    zone: dict[str, Any],
) -> None:
    er.async_get(hass).async_get_or_create(
        "sensor", "test", "reg_none", suggested_object_id="test_reg_none"
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling", current_humidity=50)),
            WEATHER: ("sunny", weather_attrs(90)),
            "humidifier.test_dehum": ("on", None),
        },
    )

    samples = await seed(hass, freezer, home_cfg(**home), zone_cfg(**zone))

    assert samples == []
    (warning,) = warnings_from(caplog, "history")
    assert missing in warning


def test_dropping_repeated_values_is_lossless() -> None:
    def at(minutes: int) -> datetime:
        return T0 + timedelta(minutes=minutes)

    raw = {
        # Repeats, and a gap longer than the 30-minute fill.
        "t": [
            (at(0), "75"),
            (at(5), "75"),
            (at(10), "unavailable"),
            (at(20), "unavailable"),
            (at(55), "unavailable"),
            (at(60), "75"),
            (at(70), "75"),
            (at(80), "76"),
        ],
        "out": [(at(0), "90"), (at(30), "90")],
        "action": [(at(0), "cooling"), (at(12), "cooling"), (at(40), "idle"), (at(50), "idle")],
        "power": [(at(0), "2000"), (at(10), "2000"), (at(40), "0")],
    }
    roles = ResampleRoles(
        t_in=["t"],
        t_out="out",
        hvac_action="action",
        power="power",
        power_kind="W",
        unit=UNIT_F,
    )
    deduped = {key: _extend_changes([], series) for key, series in raw.items()}

    assert deduped["t"] == [
        (at(0), "75"),
        (at(10), "unavailable"),
        (at(60), "75"),
        (at(80), "76"),
    ]
    assert len(deduped["action"]) == 2
    # Joining chunks drops a repeat at the start of the next chunk too.
    joined = [(at(0), "90")]
    _join_chunk(joined, [(at(30), "90"), (at(40), "91")])
    assert joined == [(at(0), "90"), (at(40), "91")]
    # Different values at the join, and empty chunks, are kept as they are.
    _join_chunk(joined, [(at(50), "92")])
    _join_chunk(joined, [])
    assert joined == [(at(0), "90"), (at(40), "91"), (at(50), "92")]
    first: list[tuple[datetime, str]] = []
    _join_chunk(first, [(at(0), "75")])
    assert first == [(at(0), "75")]
    # Deduped chunks joined give the same series as deduping it all at once.
    chunks = [raw["t"][:2], raw["t"][2:5], raw["t"][5:7], raw["t"][7:]]
    by_chunk: list[tuple[datetime, str]] = []
    for chunk in chunks:
        _join_chunk(by_chunk, _extend_changes([], chunk))
    assert by_chunk == deduped["t"]
    end = at(120)
    assert resample(deduped, roles, T0, end) == resample(raw, roles, T0, end)


async def test_seed_resamples_off_the_event_loop(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
        },
    )
    threads: list[threading.Thread] = []

    def spy(*args: Any, **kwargs: Any) -> list[Sample]:
        threads.append(threading.current_thread())
        return resample(*args, **kwargs)

    with patch("custom_components.comfort_optimizer.history.resample", spy):
        samples = await seed(hass, freezer, home_cfg(), zone_cfg())

    assert len(samples) == 4
    assert threads
    assert threading.main_thread() not in threads


async def test_zone_store_decodes_samples_off_the_event_loop(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass_storage[SAMPLES_KEY] = {
        "version": 1,
        "key": SAMPLES_KEY,
        "data": {"samples": [GOOD_ROW]},
    }
    threads: list[threading.Thread] = []
    decode = store_module._decode_samples

    def spy(data: Any) -> list[Sample]:
        threads.append(threading.current_thread())
        return decode(data)

    with patch.object(store_module, "_decode_samples", spy):
        samples, *_ = await ZoneStore(hass, ENTRY_ID, ZONE_ID).async_load()

    assert len(samples) == 1
    assert threads
    assert threading.main_thread() not in threads


async def test_seed_one_kw_sensor_as_hvac_and_dehumidifier_power(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="custom_components.comfort_optimizer.history")
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
            "humidifier.test_dehum": ("on", None),
            POWER: ("2", {"unit_of_measurement": "kW"}),
        },
    )

    # One kW sensor as both the HVAC power (kept in kW) and the dehumidifier
    # power (scaled to W, under its own key): each role reads it correctly.
    samples = await seed(
        hass,
        freezer,
        home_cfg(),
        zone_cfg(
            power_sensor=POWER,
            dehumidifier="humidifier.test_dehum",
            dehum_power_sensor=POWER,
        ),
    )

    assert len(samples) == 4
    # 2 kW for 15 minutes, as HVAC energy and as dehumidifier energy (2000 W).
    assert [s.e_cool for s in samples] == pytest.approx([0.5] * 4)
    assert [s.e_dehum for s in samples] == pytest.approx([0.5] * 4)
    assert not any("different scaling" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("state", ["unavailable", "unknown"])
@pytest.mark.parametrize(
    ("entity_id", "home", "zone"),
    [
        # Needed for its current_humidity (no humidity sensors).
        (CLIMATE, {}, {}),
        # Needed for its temperature_unit (no outdoor temperature sensor).
        (WEATHER, {}, {}),
    ],
)
async def test_seed_skipped_while_climate_or_weather_is_unavailable(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    state: str,
    entity_id: str,
    home: dict[str, Any],
    zone: dict[str, Any],
) -> None:
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling", current_humidity=50)),
            WEATHER: ("sunny", weather_attrs(90)),
        },
    )
    # As restored from the registry at startup: no attributes.
    freezer.move_to(T0)
    hass.states.async_set(entity_id, state, {"restored": True})

    samples = await seed(hass, freezer, home_cfg(**home), zone_cfg(**zone))

    assert samples == []
    (warning,) = warnings_from(caplog, "history")
    assert entity_id in warning
    assert "unavailable or unknown" in warning


async def test_seed_registry_unit_of_an_unavailable_sensor(
    recorder_mock: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = er.async_get(hass).async_get_or_create(
        "sensor", "test", "reg_c", suggested_object_id="test_reg_c", unit_of_measurement=UNIT_C
    )
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            entry.entity_id: ("25", {"unit_of_measurement": UNIT_C}),
        },
    )
    # Unavailable now, without its unit: the registry unit is used, not the home unit.
    freezer.move_to(T0)
    hass.states.async_set(entry.entity_id, "unavailable", {"restored": True})

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(temp_sensors=[entry.entity_id]))

    assert [s.t_in for s in samples] == pytest.approx([77] * 4)


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        # A live sensor's unit is kept while it is unavailable: 25 C is 77 F.
        ({"unit_of_measurement": UNIT_C}, 77),
        # Not in the registry and no unit at all: not guessed.
        ({}, None),
    ],
)
async def test_seed_unit_of_an_unregistered_unavailable_sensor(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    attributes: dict[str, str],
    expected: float | None,
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    sensor = "sensor.test_unregistered"
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            sensor: ("25", {"unit_of_measurement": UNIT_C}),
        },
    )
    freezer.move_to(T0)
    hass.states.async_set(sensor, "unavailable", attributes)

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(temp_sensors=[sensor]))

    if expected is None:
        assert samples == []
        (warning,) = warnings_from(caplog, "history")
        assert sensor in warning
    else:
        assert [s.t_in for s in samples] == pytest.approx([expected] * 4)
        assert warnings_from(caplog, "history") == []


async def test_seed_power_unit_of_an_unregistered_unavailable_sensor(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(75, "cooling")),
            WEATHER: ("sunny", weather_attrs(90)),
            POWER: ("2000", {"unit_of_measurement": "W"}),
        },
    )
    # Unavailable now and not in the registry: the W its state still carries is used.
    freezer.move_to(T0)
    hass.states.async_set(POWER, "unavailable", {"unit_of_measurement": "W"})

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(power_sensor=POWER))

    # 2000 W for 15 minutes.
    assert [s.e_cool for s in samples] == pytest.approx([0.5] * 4)
    assert warnings_from(caplog, "history") == []


@pytest.mark.parametrize(
    ("options", "device_class", "reading", "expected"),
    [
        # The user's display-unit override (F) over the integration's unit (C).
        ({"sensor": {"unit_of_measurement": UNIT_F}}, "temperature", "77", 77),
        # The unit suggested at registration.
        ({"sensor.private": {"suggested_unit_of_measurement": UNIT_F}}, "temperature", "77", 77),
        # The user's override wins over the suggested unit.
        (
            {
                "sensor": {"unit_of_measurement": UNIT_F},
                "sensor.private": {"suggested_unit_of_measurement": UNIT_C},
            },
            "temperature",
            "77",
            77,
        ),
        # Without a device class with a unit converter HA ignores the
        # override, and so does seeding: the registered unit (C) is used.
        ({"sensor": {"unit_of_measurement": UNIT_F}}, None, "25", 77),
    ],
)
async def test_seed_registry_unit_honours_the_display_unit_override(
    recorder_mock: Recorder,
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    options: dict[str, dict[str, str]],
    device_class: str | None,
    reading: str,
    expected: float,
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "sensor",
        "test",
        "reg_c",
        suggested_object_id="test_reg_c",
        unit_of_measurement=UNIT_C,
        original_device_class=device_class,
    )
    for domain, domain_options in options.items():
        registry.async_update_entity_options(entry.entity_id, domain, domain_options)
    # HA checks the override against the integration's device class only; a
    # class the user set, which differs here either way, is ignored.
    registry.async_update_entity(
        entry.entity_id, device_class="humidity" if device_class else "temperature"
    )
    shown = UNIT_F if device_class else UNIT_C
    await record(
        hass,
        freezer,
        T0 - timedelta(hours=1),
        {
            CLIMATE: ("cool", climate_attrs(60, "idle")),
            WEATHER: ("sunny", weather_attrs(90)),
            entry.entity_id: (reading, {"unit_of_measurement": shown}),
        },
    )
    freezer.move_to(T0)
    hass.states.async_remove(entry.entity_id)

    samples = await seed(hass, freezer, home_cfg(), zone_cfg(temp_sensors=[entry.entity_id]))

    assert [s.t_in for s in samples] == pytest.approx([expected] * 4)


def test_thermal_record_without_stored_heat_fields_still_loads() -> None:
    old = store_module._encode_thermal(THERMAL)
    del old["b"], old["rmse_simple"]
    params = store_module._decode_thermal(old)
    assert params.b == 0.0
    assert params.rmse_simple is None


def test_thermal_record_with_an_unknown_field_is_rejected() -> None:
    data = {**store_module._encode_thermal(THERMAL), "extra": 1}
    with pytest.raises(ValueError):
        store_module._decode_thermal(data)

"""Persistence: per-zone samples, models and runtime state, and per-home state.

Each zone has two files, both version 1:
- `comfort_optimizer.<entry_id>.<zone_id>`: the fitted models and the zone's
  runtime state, written at once on every change (small, written often).
- `comfort_optimizer.<entry_id>.<zone_id>.samples`: the resampled history
  (about 11.5k samples), written compactly after a 60 s delay so a burst of
  updates costs one flash write.

The home has one file, `comfort_optimizer.<entry_id>.home`, version 1. Its
changes that must survive a crash are saved at once, the monitor and cost
churn after a 30 s delay.

A delayed save is flushed (written at once) at unload, so a reload loads the
newest data. Removing a zone's or a home's files goes through the live Store
objects when there are any (`async_remove_zone_stores`,
`async_remove_home_stores`): that cancels their pending delayed saves, so a
removed file never comes back.

A file that cannot be read (corrupt, the wrong shape, or a newer version) never
raises: one warning is logged and that file's defaults are used. The other
files are unaffected.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import fields
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .core.types import HumidityParams, Sample, ThermalParams
from .core.validation import finite_float, is_aware

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
SAMPLE_RETENTION = timedelta(days=120)
SAMPLES_SAVE_DELAY = 60  # seconds
HOME_SAVE_DELAY = 30  # seconds
# hass.data key of the live Store objects, by storage key.
_LIVE_STORES = f"{DOMAIN}_live_stores"

# The on-disk order of a sample row. Changing it needs a new store version.
_SAMPLE_FIELDS = (
    "t",
    "t_in",
    "t_out",
    "e_cool",
    "e_heat",
    "rh_in",
    "dew_out",
    "e_dehum",
    "occupied",
)
_THERMAL_FIELDS = frozenset(f.name for f in fields(ThermalParams))
_STORED_HEAT_FIELDS = frozenset({"b", "rmse_simple"})
_HUMIDITY_FIELDS = frozenset(f.name for f in fields(HumidityParams))

type ZoneData = tuple[list[Sample], ThermalParams | None, HumidityParams | None, dict[str, Any]]


def _zone_key(entry_id: str, zone_id: str) -> str:
    return f"{DOMAIN}.{entry_id}.{zone_id}"


def _samples_key(entry_id: str, zone_id: str) -> str:
    return f"{_zone_key(entry_id, zone_id)}.samples"


def _home_key(entry_id: str) -> str:
    return f"{DOMAIN}.{entry_id}.home"


def _live_stores(hass: HomeAssistant) -> dict[str, Store[Any]]:
    return hass.data.setdefault(_LIVE_STORES, {})


def _live_store(hass: HomeAssistant, key: str, **kwargs: Any) -> Store[Any]:
    """A new Store for `key`, registered as the live one (removal goes through it)."""
    store: Store[Any] = Store(hass, STORE_VERSION, key, **kwargs)
    _live_stores(hass)[key] = store
    return store


def _release(hass: HomeAssistant, store: Store[Any]) -> None:
    """Drop `store` from the live registry if it is still the live one for its key."""
    live = _live_stores(hass)
    if live.get(store.key) is store:
        del live[store.key]


async def _async_remove_key(hass: HomeAssistant, key: str) -> None:
    """Delete one file through its live Store if there is one.

    `Store.async_remove` cancels that instance's pending delayed save; a new
    Store object could not, and the pending write would bring the file back.
    """
    store = _live_stores(hass).pop(key, None)
    if store is None:
        store = Store(hass, STORE_VERSION, key)
    await store.async_remove()


class ZoneStore:
    """The stored samples, models and runtime state of one zone.

    The runtime state dict holds `pause_until`, `occupancy`, `shadow`,
    `model_low_conf_reason`, `model_climate` and `climate_swapped_at` (see
    `ZoneRuntime.state_dict`);
    it must be JSON-serialisable.
    Call `async_load` before saving the models or the state (they share a
    file, and each save writes the other half as last loaded or saved);
    saving them first raises RuntimeError.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str, zone_id: str) -> None:
        self._hass = hass
        self._store = _live_store(hass, _zone_key(entry_id, zone_id))
        # Serialised off the event loop: the data is an immutable snapshot.
        self._samples_store = _live_store(
            hass, _samples_key(entry_id, zone_id), serialize_in_event_loop=False
        )
        self._thermal: ThermalParams | None = None
        self._humidity: HumidityParams | None = None
        self._state: dict[str, Any] = {}
        self._loaded = False
        # The samples last given to the delayed save, until flushed (None: none).
        self._pending_samples: tuple[Sample, ...] | None = None

    async def async_load(self) -> ZoneData:
        """Return (samples, thermal params, humidity params, runtime state)."""
        # About 11.5k rows: decoded off the event loop.
        samples = await _async_load(
            self._samples_store, _decode_samples, [], in_executor=True
        )
        self._thermal, self._humidity, self._state = await _async_load(
            self._store, _decode_zone, (None, None, {})
        )
        self._loaded = True
        return samples, self._thermal, self._humidity, dict(self._state)

    async def async_save_samples(self, samples: Iterable[Sample]) -> None:
        """Save `samples` after the save delay, dropping those older than 120 days."""
        cutoff = dt_util.utcnow() - SAMPLE_RETENTION
        kept = tuple(s for s in samples if s.t >= cutoff)
        self._pending_samples = kept
        self._samples_store.async_delay_save(lambda: _encode_samples(kept), SAMPLES_SAVE_DELAY)

    async def async_flush(self) -> None:
        """Write the samples saved since the last flush now (cancelling a pending delay).

        Nothing when no samples were saved since. If the delayed save has
        already run, this writes the same samples once more.
        """
        kept, self._pending_samples = self._pending_samples, None
        if kept is not None:
            await self._samples_store.async_save(_encode_samples(kept))

    async def async_save_models(
        self, thermal: ThermalParams | None, humidity: HumidityParams | None
    ) -> None:
        """Save the fitted models now."""
        self._check_loaded()
        self._thermal, self._humidity = thermal, humidity
        await self._async_save_zone()

    async def async_save_state(self, state: Mapping[str, Any]) -> None:
        """Save the runtime state now."""
        self._check_loaded()
        self._state = dict(state)
        await self._async_save_zone()

    def _check_loaded(self) -> None:
        if not self._loaded:
            raise RuntimeError(
                "ZoneStore.async_load must be called before saving models or state"
            )

    async def async_remove(self) -> None:
        """Delete both of the zone's files, cancelling a pending samples save."""
        self._pending_samples = None
        for store in (self._store, self._samples_store):
            _release(self._hass, store)
            await store.async_remove()

    def release(self) -> None:
        """Drop both Store objects from the live registry (at unload, once flushed)."""
        for store in (self._store, self._samples_store):
            _release(self._hass, store)

    async def _async_save_zone(self) -> None:
        await self._store.async_save(
            {
                "thermal": None if self._thermal is None else _encode_thermal(self._thermal),
                "humidity": None if self._humidity is None else _encode_humidity(self._humidity),
                "state": self._state,
            }
        )


class HomeStore:
    """The stored runtime state of the home.

    It holds the zone ids, the window machine dict, the comfort-minutes
    counters, the cost-today accumulator and the enabled flag (see
    `HomeCoordinator._home_dict`); it must be JSON-serialisable.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._store = _live_store(hass, _home_key(entry_id))

    async def async_load(self) -> dict[str, Any]:
        """Return the stored home state ({} if there is none)."""
        return await _async_load(self._store, _decode_home, {})

    async def async_save(self, data: Mapping[str, Any]) -> None:
        """Save the home state now (this cancels a pending delayed save)."""
        await self._store.async_save(dict(data))

    def async_delay_save(self, data: Mapping[str, Any]) -> None:
        """Save the home state after HOME_SAVE_DELAY (a later call replaces it)."""
        snapshot = dict(data)
        self._store.async_delay_save(lambda: snapshot, HOME_SAVE_DELAY)

    def release(self) -> None:
        """Drop the Store object from the live registry (at unload, once saved)."""
        _release(self._hass, self._store)


async def async_remove_zone_stores(hass: HomeAssistant, entry_id: str, zone_id: str) -> None:
    """Delete both of a zone's files.

    Through the zone's live Store objects when there are any (the ZoneStore
    of a removed zone outlives its unload): that cancels a pending delayed
    save, which would otherwise write the file again after the removal.
    """
    for key in (_zone_key(entry_id, zone_id), _samples_key(entry_id, zone_id)):
        await _async_remove_key(hass, key)


async def async_remove_home_stores(
    hass: HomeAssistant, entry_id: str, zone_ids: Iterable[str]
) -> None:
    """Delete the home's file and the files of every zone in `zone_ids`."""
    for zone_id in zone_ids:
        await async_remove_zone_stores(hass, entry_id, zone_id)
    await _async_remove_key(hass, _home_key(entry_id))


# --- Loading ---


async def _async_load[T](
    store: Store[Any],
    decode: Callable[[Any], T],
    default: T,
    *,
    in_executor: bool = False,
) -> T:
    """Load and decode one file; on any problem log one warning and return `default`.

    With `in_executor`, the decoding runs in the executor.
    """
    try:
        data = await store.async_load()
        if data is None:
            return default
        if in_executor:
            return await store.hass.async_add_executor_job(decode, data)
        return decode(data)
    except (HomeAssistantError, NotImplementedError, ValueError, TypeError, KeyError) as err:
        _LOGGER.warning("Stored data %s is not usable, starting without it: %s", store.key, err)
        return default


def _decode_home(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("expected a dict")
    return data


def _decode_zone(data: Any) -> tuple[ThermalParams | None, HumidityParams | None, dict[str, Any]]:
    if not isinstance(data, dict) or set(data) != {"thermal", "humidity", "state"}:
        raise ValueError("expected a dict of thermal, humidity and state")
    state = data["state"]
    if not isinstance(state, dict):
        raise ValueError("state is not a dict")
    thermal = None if data["thermal"] is None else _decode_thermal(data["thermal"])
    humidity = None if data["humidity"] is None else _decode_humidity(data["humidity"])
    return thermal, humidity, state


def _decode_samples(data: Any) -> list[Sample]:
    if not isinstance(data, dict) or not isinstance(data.get("samples"), list):
        raise ValueError("expected a dict with a samples list")
    return [_decode_sample(row) for row in data["samples"]]


def _decode_sample(row: Any) -> Sample:
    if not isinstance(row, list) or len(row) != len(_SAMPLE_FIELDS):
        raise ValueError(f"a sample row needs {len(_SAMPLE_FIELDS)} values")
    t, t_in, t_out, e_cool, e_heat, rh_in, dew_out, e_dehum, occupied = row
    return Sample(
        t=_utc_time(t),
        t_in=_number(t_in),
        t_out=_number(t_out),
        e_cool=_number(e_cool),
        e_heat=_number(e_heat),
        rh_in=_optional_number(rh_in),
        dew_out=_optional_number(dew_out),
        e_dehum=_number(e_dehum),
        occupied=None if occupied is None else _flag(occupied),
    )


def _decode_thermal(data: Any) -> ThermalParams:
    # Records written before the stored-heat model have neither of its fields.
    if isinstance(data, dict) and set(data) == _THERMAL_FIELDS - _STORED_HEAT_FIELDS:
        data = {**data, "b": 0.0, "rmse_simple": None}
    _check_fields(data, _THERMAL_FIELDS, "thermal")
    return ThermalParams(
        a=_number(data["a"]),
        g=_number(data["g"]),
        c_cool=_number(data["c_cool"]),
        c_heat=_number(data["c_heat"]),
        max_cool_kwh=_number(data["max_cool_kwh"]),
        max_heat_kwh=_number(data["max_heat_kwh"]),
        rmse=_optional_number(data["rmse"]),
        n_samples=_count(data["n_samples"]),
        low_confidence=_flag(data["low_confidence"]),
        fitted_at=_utc_time(data["fitted_at"]),
        b=_number(data["b"]),
        rmse_simple=_optional_number(data["rmse_simple"]),
    )


def _decode_humidity(data: Any) -> HumidityParams:
    _check_fields(data, _HUMIDITY_FIELDS, "humidity")
    return HumidityParams(
        k_out=_number(data["k_out"]),
        k_cool=_number(data["k_cool"]),
        k_dehum=_number(data["k_dehum"]),
        rmse=_optional_number(data["rmse"]),
        n_samples=_count(data["n_samples"]),
    )


def _check_fields(data: Any, names: frozenset[str], label: str) -> None:
    if not isinstance(data, dict) or set(data) != names:
        raise ValueError(f"{label} params do not have the expected fields")


def _number(value: Any) -> float:
    number = finite_float(value)
    if number is None:
        raise ValueError("expected a finite number")
    return number


def _optional_number(value: Any) -> float | None:
    return None if value is None else _number(value)


def _count(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("expected a count")
    return value


def _flag(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ValueError("expected true or false")
    return value


def _utc_time(value: Any) -> datetime:
    parsed = dt_util.parse_datetime(value) if isinstance(value, str) else None
    if parsed is None or not is_aware(parsed):
        raise ValueError("expected an ISO time with a time zone")
    return parsed.astimezone(UTC)


# --- Saving ---


def _encode_samples(samples: tuple[Sample, ...]) -> dict[str, Any]:
    """The compact samples payload. Runs off the event loop; `samples` is immutable."""
    return {
        "samples": [
            [
                s.t.astimezone(UTC).isoformat(),
                float(s.t_in),
                float(s.t_out),
                float(s.e_cool),
                float(s.e_heat),
                None if s.rh_in is None else float(s.rh_in),
                None if s.dew_out is None else float(s.dew_out),
                float(s.e_dehum),
                None if s.occupied is None else bool(s.occupied),
            ]
            for s in samples
        ]
    }


def _encode_thermal(p: ThermalParams) -> dict[str, Any]:
    return {
        "a": float(p.a),
        "g": float(p.g),
        "c_cool": float(p.c_cool),
        "c_heat": float(p.c_heat),
        "max_cool_kwh": float(p.max_cool_kwh),
        "max_heat_kwh": float(p.max_heat_kwh),
        "rmse": None if p.rmse is None else float(p.rmse),
        "n_samples": int(p.n_samples),
        "low_confidence": bool(p.low_confidence),
        "fitted_at": p.fitted_at.astimezone(UTC).isoformat(),
        "b": float(p.b),
        "rmse_simple": None if p.rmse_simple is None else float(p.rmse_simple),
    }


def _encode_humidity(p: HumidityParams) -> dict[str, Any]:
    return {
        "k_out": float(p.k_out),
        "k_cool": float(p.k_cool),
        "k_dehum": float(p.k_dehum),
        "rmse": None if p.rmse is None else float(p.rmse),
        "n_samples": int(p.n_samples),
    }

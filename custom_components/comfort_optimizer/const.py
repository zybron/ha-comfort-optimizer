"""Constants for the Comfort Optimizer integration.

Config keys are read by later tasks from `entry.data | entry.options` (the
home) and `subentry.data` (a zone). Every home key is always present in the
options (None, or an empty list, when not set); every zone key is always
present in its subentry data.
"""

from __future__ import annotations

from dataclasses import fields
from datetime import time
from typing import Final

from .core.types import ComfortSettings

DOMAIN: Final = "comfort_optimizer"
TITLE: Final = "Comfort Optimizer"

# --- Home (config entry) ---

# entry.data: the temperature unit every stored temperature is in ("°F"/"°C",
# as core.validation.UNIT_F / UNIT_C), fixed when the home is created.
CONF_UNIT: Final = "unit"

CONF_WEATHER: Final = "weather"
CONF_PRICE_MODE: Final = "price_mode"
CONF_PRICE_SENSOR: Final = "price_sensor"
# A list of rate period dicts (see the CONF_PERIOD_* keys).
CONF_RATE_PERIODS: Final = "rate_periods"
CONF_FLAT_PRICE: Final = "flat_price"
CONF_DEFAULT_PRICE: Final = "default_price"
CONF_OUTDOOR_TEMP: Final = "outdoor_temp"
CONF_OUTDOOR_HUMIDITY: Final = "outdoor_humidity"
CONF_AQI_SENSOR: Final = "aqi_sensor"
CONF_PEOPLE: Final = "people"
CONF_NOTIFY_MODE: Final = "notify_mode"
CONF_NOTIFY_SCRIPT: Final = "notify_script"
CONF_NOTIFY_SERVICES: Final = "notify_services"
# Entity IDs of hands-off switches (input_boolean, switch or binary_sensor).
CONF_HANDS_OFF: Final = "hands_off"
CONF_HOME_WINDOW_SENSORS: Final = "home_window_sensors"

PRICE_MODE_SENSOR: Final = "sensor"
PRICE_MODE_SCHEDULE: Final = "schedule"
PRICE_MODE_FLAT: Final = "flat"
PRICE_MODES: Final = (PRICE_MODE_SENSOR, PRICE_MODE_SCHEDULE, PRICE_MODE_FLAT)

NOTIFY_MODE_SCRIPT: Final = "script"
NOTIFY_MODE_SERVICES: Final = "services"
NOTIFY_MODES: Final = (NOTIFY_MODE_SCRIPT, NOTIFY_MODE_SERVICES)
DEFAULT_NOTIFY_MODE: Final = NOTIFY_MODE_SCRIPT

# A rate period dict, as stored in CONF_RATE_PERIODS. It maps one to one onto
# core.types.RatePeriod: start/end are "HH:MM:SS", weekdays a sorted list of
# ints (0 = Monday), date_from/date_to a [month, day] list or None.
CONF_PERIOD_NAME: Final = "name"
CONF_PERIOD_PRICE: Final = "price"
CONF_PERIOD_WEEKDAYS: Final = "weekdays"
CONF_PERIOD_START: Final = "start"
CONF_PERIOD_END: Final = "end"
CONF_PERIOD_DATE_FROM: Final = "date_from"
CONF_PERIOD_DATE_TO: Final = "date_to"

# Every ComfortSettings field is a home config key of the same name; a zone's
# CONF_OVERRIDES holds any subset of them. Times are stored as "HH:MM:SS".
COMFORT_FIELDS: Final = tuple(f.name for f in fields(ComfortSettings))
COMFORT_TIME_FIELDS: Final = tuple(
    f.name for f in fields(ComfortSettings) if isinstance(f.default, time)
)
COMFORT_HUMIDITY_FIELDS: Final = ("humidity_goal", "unocc_humidity_goal")
# Temperature differences (not absolute temperatures).
COMFORT_DELTA_FIELDS: Final = ("dehum_max_overcool",)

# --- Zone (config subentry) ---

SUBENTRY_ZONE: Final = "zone"

CONF_NAME: Final = "name"
CONF_CLIMATE: Final = "climate"
CONF_TEMP_SENSORS: Final = "temp_sensors"
CONF_TEMP_COMBINE: Final = "temp_combine"
CONF_HUMIDITY_SENSORS: Final = "humidity_sensors"
CONF_POWER_SENSOR: Final = "power_sensor"
CONF_RATED_KW: Final = "rated_kw"
CONF_DEHUMIDIFIER: Final = "dehumidifier"
CONF_DEHUM_POWER_SENSOR: Final = "dehum_power_sensor"
CONF_DEHUM_RATED_W: Final = "dehum_rated_w"
CONF_FAN_CONTROL: Final = "fan_control"
CONF_WINDOW_SENSORS: Final = "window_sensors"
CONF_OCCUPANCY_SENSORS: Final = "occupancy_sensors"
CONF_BEDROOM: Final = "bedroom"
CONF_MIN_GAP: Final = "min_gap"
CONF_WRITE_MIN_CHANGE: Final = "write_min_change"
CONF_WRITE_MIN_INTERVAL_MIN: Final = "write_min_interval_min"
CONF_MANUAL_PAUSE_H: Final = "manual_pause_h"
CONF_UNOCC_DELAY_MIN: Final = "unocc_delay_min"
CONF_RECOVERY_MIN: Final = "recovery_min"
CONF_STALE_MIN: Final = "stale_min"
CONF_OVERRIDES: Final = "overrides"
# Notification switches. A missing key means on (True).
CONF_WINDOW_SUGGESTIONS: Final = "window_suggestions"
CONF_COMFORT_ALERTS: Final = "comfort_alerts"

TEMP_COMBINE_MEAN: Final = "mean"
TEMP_COMBINE_MIN: Final = "min"
TEMP_COMBINE_MAX: Final = "max"
TEMP_COMBINES: Final = (TEMP_COMBINE_MEAN, TEMP_COMBINE_MIN, TEMP_COMBINE_MAX)

# Zone defaults. Temperature differences are given in degrees F and converted
# with core.comfort.temp_delta.
DEFAULT_TEMP_COMBINE: Final = TEMP_COMBINE_MEAN
DEFAULT_BEDROOM: Final = False
DEFAULT_WRITE_MIN_CHANGE_F: Final = 1.0
DEFAULT_MIN_GAP_F: Final = 2.0
# min_gap must be below this (the planner rejects 10 F or more).
MIN_GAP_LIMIT_F: Final = 10.0
DEFAULT_WRITE_MIN_INTERVAL_MIN: Final = 30
DEFAULT_MANUAL_PAUSE_H: Final = 3
DEFAULT_UNOCC_DELAY_MIN: Final = 30
DEFAULT_RECOVERY_MIN: Final = 20
DEFAULT_STALE_MIN: Final = 60

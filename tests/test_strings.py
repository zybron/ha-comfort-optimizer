"""Tests for strings.json and its English translation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from custom_components.comfort_optimizer.const import (
    NOTIFY_MODES,
    PRICE_MODES,
    TEMP_COMBINES,
)
from custom_components.comfort_optimizer.zone import ZoneStatus

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components/comfort_optimizer"
STRINGS = INTEGRATION / "strings.json"
EN = INTEGRATION / "translations/en.json"

HOME_ERRORS = {
    "entity_not_found",
    "entity_unavailable",
    "price_sensor_required",
    "price_sensor_no_forecast",
    "flat_price_required",
    "default_price_required",
    "notify_script_required",
    "notify_services_required",
    "comfort_invalid",
    "weekdays_required",
    "period_empty",
    "date_invalid",
    "name_required",
}
ZONE_ERRORS = {
    "entity_not_found",
    "entity_unavailable",
    "climate_no_heat_cool",
    "rated_kw_required",
    "dehum_rated_w_required",
    "min_gap_invalid",
    "name_required",
    "name_taken",
    "comfort_invalid",
}


def load() -> dict[str, Any]:
    return json.loads(STRINGS.read_text(encoding="utf-8"))


def walk(node: Any) -> list[str]:
    if isinstance(node, dict):
        return [s for value in node.values() for s in walk(value)]
    return [node]


def test_translation_is_byte_identical() -> None:
    assert EN.read_bytes() == STRINGS.read_bytes()


def test_strings_are_plain_ascii() -> None:
    STRINGS.read_bytes().decode("ascii")
    for text in walk(load()):
        assert isinstance(text, str)
        assert text == text.strip()
        assert text.isascii()


def test_error_keys_have_strings() -> None:
    strings = load()
    assert set(strings["config"]["error"]) == HOME_ERRORS
    # Only the options flow edits rate periods and has zones to check.
    assert set(strings["options"]["error"]) == HOME_ERRORS | {
        "rate_periods_required",
        "zone_overrides_invalid",
    }
    assert "{zone}" in strings["options"]["error"]["zone_overrides_invalid"]
    assert set(strings["config_subentries"]["zone"]["initiate_flow"]) == {
        "user",
        "reconfigure",
    }
    assert set(strings["config_subentries"]["zone"]["error"]) == ZONE_ERRORS
    assert set(strings["config"]["abort"]) == {"already_configured"}


def test_sections() -> None:
    assert set(load()) == {
        "config",
        "options",
        "config_subentries",
        "selector",
        "issues",
        "entity",
        "exceptions",
    }


def test_entity_names() -> None:
    entity = load()["entity"]
    names = {
        platform: {key: value["name"] for key, value in keys.items()}
        for platform, keys in entity.items()
    }
    assert names == {
        "binary_sensor": {"windows_favorable": "Windows favorable"},
        "button": {
            "resume": "Resume",
            "reset_learning": "Reset learning",
            "relearn_baseline": "Re-learn baseline",
            "reset_overrides": "Reset to home values",
        },
        "number": {
            "max_temp": "Max temperature",
            "min_temp_awake": "Min temperature awake",
            "min_temp_asleep": "Min temperature asleep",
            "humidity_goal": "Humidity goal",
            "unocc_max_temp": "Away max temperature",
            "unocc_min_temp": "Away min temperature",
        },
        "sensor": {
            "cost_today": "Cost today",
            "saved_today": "Est. saved",
            "minutes_outside_today": "Minutes outside today",
            "minutes_outside_month": "Minutes outside month",
            "status": "Status",
            "target_low": "Target low",
            "target_high": "Target high",
            "reason": "Reason",
            "model_error": "Model error",
        },
        "switch": {
            "enabled": "Enabled",
            "windows_open": "Windows open",
            "window_suggestions": "Window suggestions",
            "comfort_alerts": "Comfort alerts",
            "shadow_mode": "Shadow mode",
        },
        "time": {
            "sleep_start": "Sleep start",
            "sleep_end": "Sleep end",
            "quiet_start": "Quiet start",
            "quiet_end": "Quiet end",
        },
    }
    # Every zone status has a state string.
    assert set(entity["sensor"]["status"]["state"]) == {s.value for s in ZoneStatus}


def test_exceptions_have_strings() -> None:
    exceptions = load()["exceptions"]
    assert set(exceptions) == {
        "windows_from_sensors",
        "comfort_invalid",
        "zone_overrides_invalid",
        "zone_not_found",
        "entry_not_found",
        "invalid_value",
        "not_loaded",
    }
    assert "{zone}" in exceptions["zone_overrides_invalid"]["message"]
    assert (
        exceptions["windows_from_sensors"]["message"]
        == "The window state comes from the window sensors in this home"
    )


def test_issues_have_strings() -> None:
    issues = load()["issues"]
    assert set(issues) == {"write_not_applied", "price_source_unavailable"}
    for issue in issues.values():
        assert set(issue) == {"title", "description"}
    for text in issues["write_not_applied"].values():
        assert "{zone}" in text


def test_selector_options_have_strings() -> None:
    selectors = load()["selector"]
    assert set(selectors["price_mode"]["options"]) == set(PRICE_MODES)
    assert set(selectors["notify_mode"]["options"]) == set(NOTIFY_MODES)
    assert set(selectors["temp_combine"]["options"]) == set(TEMP_COMBINES)
    assert set(selectors["weekday"]["options"]) == {str(d) for d in range(7)}


def test_steps_label_every_field() -> None:
    """Every data_description key is also in data (as hassfest requires)."""
    strings = load()
    flows = [
        strings["config"],
        strings["options"],
        strings["config_subentries"]["zone"],
    ]
    for flow in flows:
        for step in flow["step"].values():
            assert set(step.get("data_description", {})) <= set(step.get("data", {}))
            for section in step.get("sections", {}).values():
                assert set(section.get("data_description", {})) <= set(
                    section.get("data", {})
                )


def test_overcool_description_names_the_planned_setpoint() -> None:
    """dehum_max_overcool lowers the planned cooling setpoint, not the maximum."""
    wanted = "How far below the planned cooling setpoint cooling may go to remove humidity."
    strings = load()
    flows = [
        strings["config"],
        strings["options"],
        strings["config_subentries"]["zone"],
    ]
    found = []
    for flow in flows:
        for step in flow["step"].values():
            for part in (step, *step.get("sections", {}).values()):
                text = part.get("data_description", {}).get("dehum_max_overcool")
                if text is not None:
                    found.append(text)
    assert found
    assert set(found) == {wanted}

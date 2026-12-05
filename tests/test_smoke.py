"""Smoke tests for the repository skeleton."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components/comfort_optimizer"


def test_manifest_valid():
    m = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    assert m["domain"] == "comfort_optimizer"
    assert m["version"] == "0.1.1"
    assert m["config_flow"] is True
    assert m["requirements"] == []


def test_core_has_no_homeassistant_imports():
    core = INTEGRATION / "core"
    assert core.is_dir(), core
    for p in core.rglob("*.py"):
        assert "homeassistant" not in p.read_text(encoding="utf-8"), p

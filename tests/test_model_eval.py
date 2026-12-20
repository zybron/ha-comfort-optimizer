"""Tests for tools/model_eval.py (core only, synthetic data)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from tests.core._stubs import register_bare_packages

register_bare_packages()

from tests.core.test_model import heat_samples  # noqa: E402

TOOL = Path(__file__).resolve().parents[1] / "tools" / "model_eval.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("comfort_model_eval", TOOL)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["comfort_model_eval"] = module
    spec.loader.exec_module(module)
    return module


def _store_file(folder: Path) -> Path:
    rows = [
        [s.t.isoformat(), s.t_in, s.t_out, s.e_cool, s.e_heat, None, None, 0.0, None]
        for s in heat_samples(0.15)
    ]
    path = folder / "samples"
    path.write_text(json.dumps({"data": {"samples": rows}}), encoding="utf-8")
    return path


def test_walk_forward_shows_the_stored_heat_model_is_better(
    tmp_path: Path, capsys: Any
) -> None:
    tool = _load()
    result = tool.evaluate(tool.read_samples(_store_file(tmp_path)), "F", "2026-07-12")
    assert len(result.nights) >= 5
    assert result.ratio < 0.7
    assert result.worst_difference < 0.2
    assert tool.main([str(tmp_path / "samples"), "--from", "2026-07-12"]) == 0
    assert "ratio" in capsys.readouterr().out

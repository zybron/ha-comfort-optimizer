"""Let the pure-Python core be imported without the HA runtime installed.

Core modules are imported under their canonical names
(``custom_components.comfort_optimizer.core.*``). Importing that path normally
executes the integration's ``__init__.py``, which needs the HA package. When
that package is not installed (local Windows runs), `register_bare_packages`
registers bare package modules for the two parent packages so only ``core``
is loaded. When it is installed (container, CI), it does nothing: the real
packages are used.

Shared by tests/core/conftest.py and tests/test_replay.py.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]


def register_bare_packages() -> None:
    """Register the bare parent packages when Home Assistant is not installed."""
    if importlib.util.find_spec("homeassistant") is not None:
        return
    for name, path in (
        ("custom_components", _ROOT / "custom_components"),
        (
            "custom_components.comfort_optimizer",
            _ROOT / "custom_components" / "comfort_optimizer",
        ),
    ):
        if name not in sys.modules:
            module = types.ModuleType(name)
            module.__path__ = [str(path)]
            sys.modules[name] = module

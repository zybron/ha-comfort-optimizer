"""Let the pure-Python core tests run without the HA runtime installed.

See tests/core/_stubs.py: without Home Assistant installed, bare parent
packages are registered so importing
``custom_components.comfort_optimizer.core.*`` loads only ``core``. With it
installed (container, CI), nothing changes.
"""

from __future__ import annotations

from tests.core._stubs import register_bare_packages

register_bare_packages()

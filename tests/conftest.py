"""Shared fixtures for the Home Assistant tests.

This file must not import Home Assistant at module level: the pure core
tests under tests/core also load it, and they run without HA installed
(see tests/core/conftest.py).
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(request: pytest.FixtureRequest) -> None:
    """Load custom_components/ in every test that uses the `hass` fixture.

    The recorder's database must be prepared before `hass` is created, so a
    test that uses `recorder_mock` gets it set up first.
    """
    if "hass" in request.fixturenames:
        if "recorder_mock" in request.fixturenames:
            request.getfixturevalue("recorder_mock")
        request.getfixturevalue("enable_custom_integrations")


@pytest.fixture(autouse=True)
def no_recorder_seeding(request: pytest.FixtureRequest) -> Generator[None]:
    """Zones seed nothing in tests without a recorder, and say nothing.

    Without a loaded recorder `history.async_seed_samples` logs its (ruled,
    R12.7) warning and returns []. The harness loads no recorder unless a
    test asks for `recorder_mock`, so every other test with a zone would log
    it. This stub returns the same [] silently; the warning itself is tested
    in test_store_history (`test_seed_without_recorder`, a direct call).
    """
    if "hass" not in request.fixturenames or "recorder_mock" in request.fixturenames:
        yield
        return
    with patch(
        "custom_components.comfort_optimizer.zone.async_seed_samples",
        AsyncMock(return_value=[]),
    ):
        yield


class _FrozenClockSlowCallbacks(logging.Filter):
    """Drops asyncio's slow-callback reports ("Executing <...> took N seconds")."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not (
            isinstance(record.msg, str)
            and record.msg.startswith("Executing ")
            and " took " in record.msg
        )


class _FrozenClockAccessLog(logging.Filter):
    """Drops aiohttp's access-log failure under a frozen clock.

    freezegun's `time.localtime` has no `tm_gmtoff`, so aiohttp's
    AccessLogger._get_local_time (aiohttp/web_log.py) raises TypeError and
    logs "Error in logging" for every request of the test HTTP client.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not (record.msg == "Error in logging" and isinstance(exc, TypeError))


@pytest.fixture(autouse=True)
def quiet_frozen_clock(request: pytest.FixtureRequest) -> Generator[None]:
    """Silence the frozen clock's false reports in tests that use `freezer`.

    The harness runs the loop in debug mode (pytest_homeassistant/plugins.py,
    `enable_event_loop_debug`), which reports any step whose loop time
    exceeds 0.1 s. `freezer.tick` / `move_to` jump the monotonic clock the
    loop reads, so a step that spans a jump is reported as taking minutes or
    hours. The test HTTP client's access log fails too (see
    `_FrozenClockAccessLog`). Tests without `freezer` keep both.
    """
    if "freezer" not in request.fixturenames:
        yield
        return
    filters = [
        (logging.getLogger("asyncio"), _FrozenClockSlowCallbacks()),
        (logging.getLogger("aiohttp.access"), _FrozenClockAccessLog()),
    ]
    for log, quiet in filters:
        log.addFilter(quiet)
    try:
        yield
    finally:
        for log, quiet in filters:
            log.removeFilter(quiet)

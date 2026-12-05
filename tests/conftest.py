# Version: 2026-12-05 - Gemensamma pytest-fixturer och deprecation-skydd för Power Cost Tracker
"""Pytest-konfiguration och gemensamma fixturer för Power Cost Tracker."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def assert_no_ha_deprecation_logs(
    caplog: pytest.LogCaptureFixture,
) -> Iterator[None]:
    """Kontrollerar loggar efter varje test så Home Assistant inte varnat för utfasad kod."""
    yield
    for record in caplog.records:
        message = record.getMessage()
        message_lower = message.lower()
        if "detected that custom integration" in message_lower or (
            "power_cost_tracker" in message_lower and "deprecat" in message_lower
        ):
            pytest.fail(
                f"Home Assistant loggade en utfasningsvarning under testet: {message}"
            )


@pytest.fixture
def enable_custom_integrations_for_test(
    enable_custom_integrations: None,
) -> None:
    """Aktiverar laddning av anpassade integrationer när ett test begär det."""


@pytest.fixture
def mock_hass() -> MagicMock:
    """Skapar en lättviktig mock av Home Assistant-objektet för enhetstester."""
    hass = MagicMock()
    hass.config.path = MagicMock(side_effect=lambda *args: "/".join(args))
    return hass

# Version: 2026-12-05 - Gemensamma pytest-fixturer för Power Cost Tracker
"""Pytest-konfiguration och gemensamma fixturer för Power Cost Tracker."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest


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

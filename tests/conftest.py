# Version: 2026-12-05 - Gemensamma pytest-fixturer för Power Cost Tracker
"""Pytest configuration and shared fixtures for Power Cost Tracker tests."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest


@pytest.fixture
def enable_custom_integrations_for_test(
    enable_custom_integrations: None,
) -> None:
    """Enable loading custom integrations when explicitly requested."""


@pytest.fixture
def mock_hass() -> MagicMock:
    """Create a lightweight mock Home Assistant object for unit tests."""
    hass = MagicMock()
    hass.config.path = MagicMock(side_effect=lambda *args: "/".join(args))
    return hass

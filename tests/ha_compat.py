# Version: 2026-12-05 - Kompatibilitetsbrygga mellan pytest-homeassistant-custom-component och HA Core dev
"""Kompatibilitetsmodul för testhjälpare i både stabil CI och HA Core dev."""

from __future__ import annotations

try:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_fire_time_changed_exact,
        mock_restore_cache,
        mock_restore_cache_with_extra_data,
    )
except ImportError:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_fire_time_changed_exact,
        mock_restore_cache,
        mock_restore_cache_with_extra_data,
    )

__all__ = [
    "MockConfigEntry",
    "async_fire_time_changed",
    "async_fire_time_changed_exact",
    "mock_restore_cache",
    "mock_restore_cache_with_extra_data",
]

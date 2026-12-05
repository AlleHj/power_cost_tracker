# Version: 2026-12-05 - Kompatibilitetsbrygga mellan pytest-homeassistant-custom-component och HA Core dev
"""Kompatibilitetsmodul för testhjälpare i både stabil CI och HA Core dev."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import restore_state as rs
from homeassistant.helpers.json import JSONEncoder
from homeassistant.util import dt as dt_util

try:
    from pytest_homeassistant_custom_component.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_fire_time_changed_exact,
    )
    from pytest_homeassistant_custom_component.common import (
        mock_restore_cache as _plugin_mock_restore_cache,
    )
    from pytest_homeassistant_custom_component.common import (
        mock_restore_cache_with_extra_data as _plugin_mock_restore_cache_with_extra_data,
    )
except ImportError:
    from pytest_homeassistant.common import (
        MockConfigEntry,
        async_fire_time_changed,
        async_fire_time_changed_exact,
    )
    from pytest_homeassistant.common import (
        mock_restore_cache as _plugin_mock_restore_cache,
    )
    from pytest_homeassistant.common import (
        mock_restore_cache_with_extra_data as _plugin_mock_restore_cache_with_extra_data,
    )


def _load_dev_restore_cache(
    hass: HomeAssistant,
    states: Sequence[tuple[State, Mapping[str, Any] | None]],
) -> None:
    """Fyller RestoreStateData på HA Core dev-format via _async_load_stored_states.

    I Home Assistant dev har RestoreStateData ersatt det äldre attributet
    last_states med last_states_by_entity_id och last_states_by_entity_registry_id.
    När CI-jobbet Test Next kör stabila pytest-homeassistant-custom-component
    ovanpå core.git@dev säkerställer denna brygga att cachen skrivs till rätt
    intern struktur.

    Parametrar:
        hass: Home Assistant-instansen.
        states: Sekvens av (State, extra_data) som ska laddas i restore-cachen.
    """
    data = rs.async_get(hass)
    now = dt_util.utcnow()

    stored_states: list[dict[str, Any]] = []
    for state, extra_data in states:
        restored_state = state.as_dict()
        restored_state = {
            **restored_state,
            "attributes": json.loads(
                json.dumps(restored_state["attributes"], cls=JSONEncoder)
            ),
        }
        stored_states.append(
            {"state": restored_state, "extra_data": extra_data, "last_seen": now}
        )

    data._async_load_stored_states(stored_states)  # type: ignore[attr-defined]


def mock_restore_cache(hass: HomeAssistant, states: Sequence[State]) -> None:
    """Mockar restore-cachen kompatibelt med både stabil HA och HA Core dev.

    Parametrar:
        hass: Home Assistant-instansen.
        states: Sekvens av sparade State-objekt.
    """
    data = rs.async_get(hass)
    if hasattr(data, "_async_load_stored_states"):
        _load_dev_restore_cache(hass, [(state, None) for state in states])
        return
    _plugin_mock_restore_cache(hass, states)


def mock_restore_cache_with_extra_data(
    hass: HomeAssistant, states: Sequence[tuple[State, Mapping[str, Any] | None]]
) -> None:
    """Mockar restore-cachen med extra_data kompatibelt med både stabil HA och HA dev.

    Parametrar:
        hass: Home Assistant-instansen.
        states: Sekvens av (State, extra_data)-par.
    """
    data = rs.async_get(hass)
    if hasattr(data, "_async_load_stored_states"):
        _load_dev_restore_cache(hass, states)
        return
    _plugin_mock_restore_cache_with_extra_data(hass, states)


__all__ = [
    "MockConfigEntry",
    "async_fire_time_changed",
    "async_fire_time_changed_exact",
    "mock_restore_cache",
    "mock_restore_cache_with_extra_data",
]

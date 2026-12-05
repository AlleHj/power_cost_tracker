# Version: 2026-12-05 - Knappplattform för Power Cost Tracker
"""Knappplattform för manuell nollställning i Power Cost Tracker."""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, MANUFACTURER, MODEL

if TYPE_CHECKING:
    from . import PowerCostTrackerConfigEntry
    from .coordinator import PowerCostTrackerCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerCostTrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Skapar och registrerar nollställningsknappen för en konfigurationspost.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten med koordinatorn i runtime_data.
        async_add_entities: Callback för att lägga till entiteter i Home Assistant.
    """
    async_add_entities([PowerCostTrackerResetButton(entry)])


class PowerCostTrackerResetButton(ButtonEntity):
    """Tryckknapp som nollställer ackumulerad kostnad och energi för en enhet."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "reset"

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar nollställningsknappen och kopplar den till enhetens DeviceInfo.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        self._coordinator: PowerCostTrackerCoordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_reset"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_press(self) -> None:
        """Utför en sista delberäkning och nollställer båda sensorerna via koordinatorn."""
        await self._coordinator.async_reset()

# Version: 2026-12-05 - Knappplattform för Power Cost Tracker
"""Button platform for Power Cost Tracker."""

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
    """Set up Power Cost Tracker reset button from a config entry."""
    async_add_entities([PowerCostTrackerResetButton(entry)])


class PowerCostTrackerResetButton(ButtonEntity):
    """Button entity to reset accumulated cost and energy for a device."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "reset"

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initialize the reset button."""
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
        """Reset accumulated energy and cost for this device."""
        await self._coordinator.async_reset()

# Version: 2026-12-05 - Initieringsmodul och livscykel för Power Cost Tracker
"""The Power Cost Tracker integration."""

from __future__ import annotations

from typing import cast

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS, SERVICE_RESET
from .coordinator import PowerCostTrackerCoordinator

type PowerCostTrackerConfigEntry = ConfigEntry[PowerCostTrackerCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def _async_update_listener(
    hass: HomeAssistant, entry: PowerCostTrackerConfigEntry
) -> None:
    """Reload the config entry when options are updated."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the Power Cost Tracker component and register domain services."""

    async def _async_handle_reset(call: ServiceCall) -> None:
        """Handle the power_cost_tracker.reset service call."""
        entry_ids = await service.async_extract_config_entry_ids(call)
        for entry_id in entry_ids:
            entry = hass.config_entries.async_get_entry(entry_id)
            if (
                entry is not None
                and entry.domain == DOMAIN
                and entry.state is ConfigEntryState.LOADED
            ):
                typed_entry = cast(PowerCostTrackerConfigEntry, entry)
                await typed_entry.runtime_data.async_reset()

    if not hass.services.has_service(DOMAIN, SERVICE_RESET):
        hass.services.async_register(DOMAIN, SERVICE_RESET, _async_handle_reset)

    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: PowerCostTrackerConfigEntry
) -> bool:
    """Set up Power Cost Tracker from a config entry."""
    coordinator = PowerCostTrackerCoordinator(hass, entry)
    entry.runtime_data = coordinator
    coordinator.async_start()

    entry.async_on_unload(coordinator.async_unload)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: PowerCostTrackerConfigEntry
) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

# Version: 2026-12-05 - Initieringsmodul och livscykel för Power Cost Tracker
"""Initieringsmodul för integrationen Power Cost Tracker."""

from __future__ import annotations

from typing import cast

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS, SERVICE_RESET
from .coordinator import PowerCostTrackerCoordinator, resolve_initial_values

type PowerCostTrackerConfigEntry = ConfigEntry[PowerCostTrackerCoordinator]

# Integrationen konfigureras uteslutande via UI-flödet (ConfigEntry), utan YAML.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def _async_update_listener(
    hass: HomeAssistant, entry: PowerCostTrackerConfigEntry
) -> None:
    """Laddar om konfigurationsposten när inställningarna i OptionsFlow har ändrats.

    Adderar eventuella nya/justerade historiska startvärden på pågående mätning
    före omladdning, men hoppar över omladdning om uppdateringen kom från nollställning.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Den uppdaterade konfigurationsposten.
    """
    coordinator = entry.runtime_data
    if coordinator.consume_suppress_reload():
        return

    new_initial_energy, new_initial_cost = resolve_initial_values(entry)
    coordinator.apply_initial_values(new_initial_energy, new_initial_cost)
    await hass.config_entries.async_reload(entry.entry_id)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Initierar komponenten och registrerar domäntjänsten för nollställning.

    Parametrar:
        hass: Home Assistant-instansen.
        config: Home Assistants konfigurationsobjekt.

    Returvärde:
        True när domäninitieringen lyckades.
    """

    async def _async_handle_reset(call: ServiceCall) -> None:
        """Hanterar anrop till tjänsten power_cost_tracker.reset.

        Löser ut alla unika konfigurationsposter från angivna entitets-,
        enhets- och områdesmål samt nollställer endast laddade instanser
        som tillhör denna domän.

        Parametrar:
            call: Tjänsteanropet med målparametrar från Home Assistant.
        """
        # async_extract_config_entry_ids deduplicerar automatiskt träffar över
        # entiteter, enheter och områden så varje instans nollställs en gång.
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
    """Startar Power Cost Tracker för en konfigurationspost.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten som ska laddas.

    Returvärde:
        True när plattformar och koordinator har startats.
    """
    coordinator = PowerCostTrackerCoordinator(hass, entry)
    entry.runtime_data = coordinator
    coordinator.async_start()

    # Registrera städning av lyssnare/timers och omladdningslyssnare på entryn
    # så att borttagning och omladdning sker utan minnesläckor.
    entry.async_on_unload(coordinator.async_unload)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: PowerCostTrackerConfigEntry
) -> bool:
    """Laddar ur plattformar och städar upp en konfigurationspost.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten som ska laddas ur.

    Returvärde:
        True om alla plattformar laddades ur utan fel.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

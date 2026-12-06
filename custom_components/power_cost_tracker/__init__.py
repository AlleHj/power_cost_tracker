# Version: 2026-12-06 - Initieringsmodul med enhetsmigrering och körningsstädning
"""Initieringsmodul för integrationen Power Cost Tracker."""

from __future__ import annotations

from typing import Final, cast

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS, SERVICE_RESET
from .coordinator import (
    PowerCostTrackerCoordinator,
    resolve_entry_device,
    resolve_initial_values,
)

type PowerCostTrackerConfigEntry = ConfigEntry[PowerCostTrackerCoordinator]

# Integrationen konfigureras uteslutande via UI-flödet (ConfigEntry), utan YAML.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_SESSION_UNIQUE_ID_SUFFIXES: Final[tuple[str, ...]] = (
    "_session_active",
    "_session_duration",
    "_session_energy",
    "_session_cost_incl_vat",
)


@callback
def _cleanup_disabled_session_entities(hass: HomeAssistant, entry_id: str) -> None:
    """Rensar bort körningsentiteter ur entity_registry när körningsspåraren är avstängd.

    Parametrar:
        hass: Home Assistant-instansen.
        entry_id: Konfigurationspostens unika entry_id.
    """
    ent_reg = er.async_get(hass)
    for ent_entry in list(er.async_entries_for_config_entry(ent_reg, entry_id)):
        if ent_entry.unique_id.endswith(_SESSION_UNIQUE_ID_SUFFIXES):
            ent_reg.async_remove(ent_entry.entity_id)


@callback
def _migrate_device_entry_type(hass: HomeAssistant, entry_id: str) -> None:
    """Uppdaterar eventuell äldre enhet av typen SERVICE till vanlig enhet (entry_type=None).

    Parametrar:
        hass: Home Assistant-instansen.
        entry_id: Konfigurationspostens unika entry_id.
    """
    dev_reg = dr.async_get(hass)
    device = resolve_entry_device(hass, entry_id)
    if device is not None and device.entry_type is not None:
        dev_reg.async_update_device(device.id, entry_type=None)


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

    if not coordinator.enable_session_tracker:
        _cleanup_disabled_session_entities(hass, entry.entry_id)

    coordinator.async_start()

    # Registrera städning av lyssnare/timers och omladdningslyssnare på entryn
    # så att borttagning och omladdning sker utan minnesläckor.
    entry.async_on_unload(coordinator.async_unload)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _migrate_device_entry_type(hass, entry.entry_id)
    coordinator.async_evaluate_initial_session()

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

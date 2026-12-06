# Version: 2026-12-06 - Binärsensor för aktiv körning med tillståndsåterställning
"""Binärsensorplattform för körningsspåraren i Power Cost Tracker."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_SESSION_FINISH_DELAY_MIN,
    ATTR_SESSION_FINISHED_AT,
    ATTR_SESSION_START_THRESHOLD_W,
    ATTR_SESSION_STARTED_AT,
    ATTR_SESSION_STOP_THRESHOLD_W,
    ATTR_WAITING_FOR_FINISH,
    DOMAIN,
    MANUFACTURER,
    MODEL,
)

if TYPE_CHECKING:
    from . import PowerCostTrackerConfigEntry
    from .coordinator import PowerCostTrackerCoordinator


def _parse_iso_attribute(last_state: State | None, attr_name: str) -> datetime | None:
    """Tolkar ett datumattribut från ett återställt State-objekt till UTC datetime.

    Parametrar:
        last_state: Senast sparat State-objekt från RestoreEntity.
        attr_name: Namnet på attributet som ska tolkas.

    Returvärde:
        UTC-normaliserad datetime om attributet är giltigt, annars None.
    """
    if last_state is None:
        return None
    raw_val = last_state.attributes.get(attr_name)
    if isinstance(raw_val, datetime):
        return dt_util.as_utc(raw_val)
    if isinstance(raw_val, str):
        parsed = dt_util.parse_datetime(raw_val)
        if parsed is not None:
            return dt_util.as_utc(parsed)
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerCostTrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Skapar och registrerar binärsensorn för aktiv körning när funktionen är påslagen.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten med koordinatorn i runtime_data.
        async_add_entities: Callback för att registrera entiteter.
    """
    if entry.runtime_data.enable_session_tracker:
        async_add_entities([PowerCostTrackerSessionActiveBinarySensor(entry)])


class PowerCostTrackerSessionActiveBinarySensor(BinarySensorEntity, RestoreEntity):
    """Binärsensor som visar om en körning pågår för den övervakade apparaten."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "session_active"
    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar binärsensorn och kopplar den till enhetens DeviceInfo.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        self._coordinator: PowerCostTrackerCoordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_session_active"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )

    @property
    def is_on(self) -> bool:
        """Returnerar True om en körning pågår just nu, annars False."""
        return self._coordinator.session_active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar starttröskel, avslutningströskel, väntetid, status och tider."""
        return {
            ATTR_SESSION_START_THRESHOLD_W: self._coordinator.session_start_threshold_w,
            ATTR_SESSION_STOP_THRESHOLD_W: self._coordinator.session_stop_threshold_w,
            ATTR_SESSION_FINISH_DELAY_MIN: self._coordinator.session_finish_delay_minutes,
            ATTR_WAITING_FOR_FINISH: self._coordinator.session_waiting_for_finish,
            ATTR_SESSION_STARTED_AT: (
                self._coordinator.session_started_at.isoformat()
                if self._coordinator.session_started_at is not None
                else None
            ),
            ATTR_SESSION_FINISHED_AT: (
                self._coordinator.session_finished_at.isoformat()
                if self._coordinator.session_finished_at is not None
                else None
            ),
        }

    @callback
    def _handle_coordinator_update(self) -> None:
        """Skriver uppdaterat tillstånd till Home Assistant när koordinatorn notifierar."""
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Återställer sparat körningstillstånd vid uppstart och prenumererar på koordinatorn."""
        await super().async_added_to_hass()

        last_state = await self.async_get_last_state()
        if last_state is not None and last_state.state in (STATE_ON, STATE_OFF):
            started_at = _parse_iso_attribute(last_state, ATTR_SESSION_STARTED_AT)
            finished_at = _parse_iso_attribute(last_state, ATTR_SESSION_FINISHED_AT)
            self._coordinator.restore_session_state(
                is_active=(last_state.state == STATE_ON),
                started_at=started_at,
                finished_at=finished_at,
            )

        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )

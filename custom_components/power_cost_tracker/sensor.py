# Version: 2026-12-05 - Sensorplattform för Power Cost Tracker
"""Sensor platform for Power Cost Tracker."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfEnergy
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_COST_RATE_SEK_PER_HOUR,
    ATTR_LAST_RESET,
    ATTR_POWER_KW,
    ATTR_TOTAL_PRICE_SEK_PER_KWH,
    CURRENCY_SEK,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    PRECISION_COST,
    PRECISION_ENERGY,
)

if TYPE_CHECKING:
    from . import PowerCostTrackerConfigEntry
    from .coordinator import PowerCostTrackerCoordinator


def _parse_restored_float(
    last_sensor_data: SensorExtraStoredData | None,
    last_state: State | None,
) -> float | None:
    """Extract a finite float from RestoreSensor extra data or last state."""
    if last_sensor_data is not None and last_sensor_data.native_value is not None:
        raw_native = last_sensor_data.native_value
        if isinstance(raw_native, (int, float, Decimal)) and not isinstance(
            raw_native, bool
        ):
            value = float(raw_native)
            if math.isfinite(value):
                return value
        elif isinstance(raw_native, str):
            stripped = raw_native.strip()
            if stripped and stripped.lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                try:
                    value = float(stripped)
                except ValueError:
                    value = math.nan
                if math.isfinite(value):
                    return value

    if last_state is not None:
        stripped = last_state.state.strip()
        if stripped and stripped.lower() not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            try:
                value = float(stripped)
            except ValueError:
                return None
            if math.isfinite(value):
                return value

    return None


def _parse_restored_last_reset(last_state: State | None) -> datetime | None:
    """Extract and normalize last_reset from a restored state's attributes."""
    if last_state is None:
        return None
    raw_reset = last_state.attributes.get(ATTR_LAST_RESET)
    if isinstance(raw_reset, datetime):
        return dt_util.as_utc(raw_reset)
    if isinstance(raw_reset, str):
        parsed = dt_util.parse_datetime(raw_reset)
        if parsed is not None:
            return dt_util.as_utc(parsed)
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerCostTrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Power Cost Tracker sensors from a config entry."""
    async_add_entities(
        [
            PowerCostTrackerCostSensor(entry),
            PowerCostTrackerEnergySensor(entry),
        ]
    )


class _PowerCostTrackerBaseSensor(RestoreSensor):
    """Base sensor shared by cost and energy entities."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(
        self,
        entry: PowerCostTrackerConfigEntry,
        unique_id_suffix: str,
    ) -> None:
        """Initialize the base sensor."""
        self._coordinator: PowerCostTrackerCoordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{unique_id_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def last_reset(self) -> datetime:
        """Return the UTC timestamp of the last counter reset."""
        return self._coordinator.last_reset

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write updated state when notified by the coordinator."""
        self.async_write_ha_state()

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Restore sensor-specific values into the coordinator."""
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        """Restore previous state and subscribe to coordinator updates."""
        await super().async_added_to_hass()

        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        restored_value = _parse_restored_float(last_sensor_data, last_state)
        restored_reset = _parse_restored_last_reset(last_state)
        if restored_value is not None or restored_reset is not None:
            self._restore_coordinator_values(restored_value, restored_reset)

        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )


class PowerCostTrackerCostSensor(_PowerCostTrackerBaseSensor):
    """Sensor tracking accumulated electricity cost in SEK."""

    _attr_translation_key = "cost"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_SEK
    _attr_suggested_display_precision = PRECISION_COST

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initialize the cost sensor."""
        super().__init__(entry, "cost")

    @property
    def native_value(self) -> float:
        """Return the accumulated cost in SEK with full floating-point precision."""
        return self._coordinator.total_cost_sek

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return current price, cost rate, and last_reset attributes."""
        return {
            ATTR_TOTAL_PRICE_SEK_PER_KWH: self._coordinator.total_price_sek_per_kwh,
            ATTR_COST_RATE_SEK_PER_HOUR: self._coordinator.cost_rate_sek_per_hour,
            ATTR_LAST_RESET: self._coordinator.last_reset.isoformat(),
        }

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Restore accumulated cost and last_reset into the coordinator."""
        value = (
            restored_value
            if restored_value is not None
            else self._coordinator.total_cost_sek
        )
        self._coordinator.restore_cost(value, restored_reset)


class PowerCostTrackerEnergySensor(_PowerCostTrackerBaseSensor):
    """Sensor tracking accumulated energy consumption in kWh."""

    _attr_translation_key = "energy"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = PRECISION_ENERGY

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initialize the energy sensor."""
        super().__init__(entry, "energy")

    @property
    def native_value(self) -> float:
        """Return the accumulated energy in kWh with full floating-point precision."""
        return self._coordinator.total_energy_kwh

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return current normalized power and last_reset attributes."""
        return {
            ATTR_POWER_KW: self._coordinator.power_kw,
            ATTR_LAST_RESET: self._coordinator.last_reset.isoformat(),
        }

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Restore accumulated energy and last_reset into the coordinator."""
        value = (
            restored_value
            if restored_value is not None
            else self._coordinator.total_energy_kwh
        )
        self._coordinator.restore_energy(value, restored_reset)

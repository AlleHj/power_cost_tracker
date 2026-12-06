# Version: 2026-12-06 - Sensorplattform med kostnadstakt och körningsspårare
"""Sensorplattform med tillståndsåterställning för Power Cost Tracker."""

from __future__ import annotations

import math
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_COST_RATE_SEK_PER_HOUR,
    ATTR_DURATION_MINUTES,
    ATTR_LAST_RESET,
    ATTR_POWER_KW,
    ATTR_SESSION_ACTIVE,
    ATTR_SESSION_COST_EXCL_VAT_SEK,
    ATTR_SESSION_FINISHED_AT,
    ATTR_SESSION_STARTED_AT,
    ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH,
    ATTR_TOTAL_PRICE_SEK_PER_KWH,
    CURRENCY_SEK,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    PRECISION_COST,
    PRECISION_DURATION,
    PRECISION_ENERGY,
    PRECISION_POWER,
    UNIT_SEK_PER_HOUR,
)

if TYPE_CHECKING:
    from . import PowerCostTrackerConfigEntry
    from .coordinator import PowerCostTrackerCoordinator


def _parse_restored_float(
    last_sensor_data: SensorExtraStoredData | None,
    last_state: State | None,
) -> float | None:
    """Extraherar ett finit flyttal från RestoreSensors extra data eller senaste state.

    Försöker först läsa exakt sparad native_value från SensorExtraStoredData för att
    bevara full decimalprecision och faller sedan tillbaka till state-strängen.

    Parametrar:
        last_sensor_data: Sparad extra sensordata från RestoreSensor.
        last_state: Senast lagrat State-objekt i Home Assistant.

    Returvärde:
        Finit flyttal om giltigt sparat värde hittas, annars None.
    """
    if last_sensor_data is not None and last_sensor_data.native_value is not None:
        raw_native = last_sensor_data.native_value
        # Exkludera bool eftersom bool är en subklass till int i Python.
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

    # Fallback till senaste tillståndssträngen om extra sensordata saknas eller är ogiltig.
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


def _parse_restored_datetime_attr(
    last_state: State | None, attr_name: str
) -> datetime | None:
    """Extraherar och normaliserar ett datumattribut till UTC från ett återställt state.

    Parametrar:
        last_state: Senast lagrat State-objekt från Home Assistant.
        attr_name: Attributnamn att läsa ut (t.ex. last_reset eller session_started_at).

    Returvärde:
        UTC-tidsstämpel som datetime om attributet är giltigt, annars None.
    """
    if last_state is None:
        return None
    raw_dt = last_state.attributes.get(attr_name)
    if isinstance(raw_dt, datetime):
        return dt_util.as_utc(raw_dt)
    if isinstance(raw_dt, str):
        parsed = dt_util.parse_datetime(raw_dt)
        if parsed is not None:
            return dt_util.as_utc(parsed)
    return None


def _parse_restored_last_reset(last_state: State | None) -> datetime | None:
    """Extraherar och normaliserar last_reset till UTC från ett återställt tillstånd.

    Parametrar:
        last_state: Senast lagrat State-objekt från Home Assistant.

    Returvärde:
        UTC-tidsstämpel som datetime om attributet är giltigt, annars None.
    """
    return _parse_restored_datetime_attr(last_state, ATTR_LAST_RESET)


def _parse_restored_float_attr(
    last_state: State | None, attr_name: str
) -> float | None:
    """Extraherar ett finit flyttalsattribut från ett återställt State-objekt.

    Parametrar:
        last_state: Senast lagrat State-objekt från Home Assistant.
        attr_name: Attributets nyckelnamn.

    Returvärde:
        Finit flyttal om attributet är giltigt, annars None.
    """
    if last_state is None:
        return None
    raw = last_state.attributes.get(attr_name)
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        val = float(raw)
        return val if math.isfinite(val) else None
    if isinstance(raw, str):
        try:
            val = float(raw.strip())
        except ValueError:
            return None
        return val if math.isfinite(val) else None
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PowerCostTrackerConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Skapar och registrerar alla sensorer för en konfigurationspost.

    Parametrar:
        hass: Home Assistant-instansen.
        entry: Konfigurationsposten med koordinatorn i runtime_data.
        async_add_entities: Callback för att registrera sensorerna.
    """
    entities: list[SensorEntity] = [
        PowerCostTrackerCostSensor(entry),
        PowerCostTrackerCostInclVatSensor(entry),
        PowerCostTrackerCostRateInclVatSensor(entry),
        PowerCostTrackerEnergySensor(entry),
        PowerCostTrackerPowerSensor(entry),
    ]
    if entry.runtime_data.enable_session_tracker:
        entities.extend(
            [
                PowerCostTrackerSessionDurationSensor(entry),
                PowerCostTrackerSessionEnergySensor(entry),
                PowerCostTrackerSessionCostInclVatSensor(entry),
            ]
        )
    async_add_entities(entities)


class _PowerCostTrackerSensorBase(SensorEntity):
    """Gemensam grundklass för sensorer med delad DeviceInfo och koordinatorlyssnare."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: PowerCostTrackerConfigEntry,
        unique_id_suffix: str,
    ) -> None:
        """Initierar gemensamma enhets- och identifieringsegenskaper för sensorn.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
            unique_id_suffix: Unikt suffix för entitetens unique_id.
        """
        self._coordinator: PowerCostTrackerCoordinator = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{unique_id_suffix}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Skriver uppdaterat sensortillstånd till Home Assistant när koordinatorn notifierar."""
        self.async_write_ha_state()

    @callback
    def _subscribe_to_coordinator(self) -> None:
        """Registrerar lyssnare på koordinatorn med automatisk städning vid borttagning."""
        self.async_on_remove(
            self._coordinator.async_add_listener(self._handle_coordinator_update)
        )


class _PowerCostTrackerBaseSensor(_PowerCostTrackerSensorBase, RestoreSensor):
    """Gemensam basklass för ackumulerande kostnads- och energisensorer med RestoreSensor-stöd."""

    _attr_state_class = SensorStateClass.TOTAL

    @property
    def last_reset(self) -> datetime:
        """Returnerar UTC-tidsstämpeln för senaste nollställning av räknaren."""
        return self._coordinator.last_reset

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Återställer sensorspecifikt värde och tidsstämpel in i koordinatorn.

        Parametrar:
            restored_value: Återställt ackumulerat värde, eller None om inget hittades.
            restored_reset: Återställd UTC-tidsstämpel för last_reset, eller None.
        """
        raise NotImplementedError

    async def async_added_to_hass(self) -> None:
        """Återställer sparat tillstånd vid uppstart och prenumererar på koordinatorn."""
        await super().async_added_to_hass()

        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        restored_value = _parse_restored_float(last_sensor_data, last_state)
        restored_reset = _parse_restored_last_reset(last_state)
        if restored_value is not None or restored_reset is not None:
            self._restore_coordinator_values(restored_value, restored_reset)

        self._subscribe_to_coordinator()


class PowerCostTrackerCostSensor(_PowerCostTrackerBaseSensor):
    """Sensor som spårar ackumulerad elkostnad i SEK."""

    _attr_translation_key = "cost"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_SEK
    _attr_suggested_display_precision = PRECISION_COST

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar kostnadssensorn.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "cost")

    @property
    def native_value(self) -> float:
        """Returnerar ackumulerad kostnad i SEK med full intern flyttalsprecision."""
        return self._coordinator.total_cost_sek

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar aktuellt sammanlagt pris, kostnadstakt och last_reset."""
        return {
            ATTR_TOTAL_PRICE_SEK_PER_KWH: self._coordinator.total_price_sek_per_kwh,
            ATTR_COST_RATE_SEK_PER_HOUR: self._coordinator.cost_rate_sek_per_hour,
            ATTR_LAST_RESET: self._coordinator.last_reset.isoformat(),
        }

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Återställer ackumulerad kostnad och last_reset till koordinatorn.

        Parametrar:
            restored_value: Återställd kostnad i SEK, eller None.
            restored_reset: Återställd tidpunkt för senaste nollställning, eller None.
        """
        value = (
            restored_value
            if restored_value is not None
            else self._coordinator.total_cost_sek
        )
        self._coordinator.restore_cost(value, restored_reset)


class PowerCostTrackerCostInclVatSensor(_PowerCostTrackerBaseSensor):
    """Sensor som spårar ackumulerad elkostnad inklusive 25 % moms i SEK."""

    _attr_translation_key = "cost_incl_vat"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_SEK
    _attr_suggested_display_precision = PRECISION_COST

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar kostnadssensorn inklusive 25 % moms.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "cost_incl_vat")

    @property
    def native_value(self) -> float | None:
        """Returnerar ackumulerad kostnad inklusive 25 % moms i SEK med full precision."""
        return self._coordinator.total_cost_incl_vat_sek

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar momsjusterat timpris, momsjusterad kostnadstakt och last_reset."""
        return {
            ATTR_TOTAL_PRICE_SEK_PER_KWH: self._coordinator.total_price_incl_vat_sek_per_kwh,
            ATTR_COST_RATE_SEK_PER_HOUR: self._coordinator.cost_rate_incl_vat_sek_per_hour,
            ATTR_LAST_RESET: self._coordinator.last_reset.isoformat(),
        }

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Återställer reservvärde för kostnad eller last_reset om bas-sensorn saknade cache.

        Parametrar:
            restored_value: Återställd kostnad inklusive moms i SEK, eller None.
            restored_reset: Återställd tidpunkt för senaste nollställning, eller None.
        """
        if restored_value is not None:
            self._coordinator.restore_cost_incl_vat(restored_value, restored_reset)
        elif restored_reset is not None:
            self._coordinator.restore_cost_incl_vat(math.nan, restored_reset)


class PowerCostTrackerCostRateInclVatSensor(_PowerCostTrackerSensorBase):
    """Sensor som visar aktuell kostnadstakt inklusive 25 % moms i SEK/h."""

    _attr_translation_key = "cost_rate_incl_vat"
    _attr_icon = "mdi:cash-clock"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UNIT_SEK_PER_HOUR
    _attr_suggested_display_precision = PRECISION_COST

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar kostnadstaktsensorn inklusive 25 % moms.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "cost_rate_incl_vat")

    @property
    def native_value(self) -> float | None:
        """Returnerar aktuell kostnadstakt inklusive 25 % moms i SEK/h, eller None vid paus."""
        return self._coordinator.cost_rate_incl_vat_sek_per_hour

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar kostnadstakt exkl. moms, timpris inkl. moms samt aktuell effekt i kW."""
        return {
            ATTR_COST_RATE_SEK_PER_HOUR: self._coordinator.cost_rate_sek_per_hour,
            ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH: (
                self._coordinator.total_price_incl_vat_sek_per_kwh
            ),
            ATTR_POWER_KW: self._coordinator.power_kw,
        }

    async def async_added_to_hass(self) -> None:
        """Prenumererar på koordinatorns uppdateringar när sensorn läggs till i HA."""
        await super().async_added_to_hass()
        self._subscribe_to_coordinator()


class PowerCostTrackerEnergySensor(_PowerCostTrackerBaseSensor):
    """Sensor som spårar ackumulerad energiförbrukning i kWh."""

    _attr_translation_key = "energy"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = PRECISION_ENERGY

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar energisensorn.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "energy")

    @property
    def native_value(self) -> float:
        """Returnerar ackumulerad energi i kWh med full intern flyttalsprecision."""
        return self._coordinator.total_energy_kwh

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar aktuell normaliserad effekt i kW och last_reset."""
        return {
            ATTR_POWER_KW: self._coordinator.power_kw,
            ATTR_LAST_RESET: self._coordinator.last_reset.isoformat(),
        }

    @callback
    def _restore_coordinator_values(
        self, restored_value: float | None, restored_reset: datetime | None
    ) -> None:
        """Återställer ackumulerad energi och last_reset till koordinatorn.

        Parametrar:
            restored_value: Återställd energimängd i kWh, eller None.
            restored_reset: Återställd tidpunkt för senaste nollställning, eller None.
        """
        value = (
            restored_value
            if restored_value is not None
            else self._coordinator.total_energy_kwh
        )
        self._coordinator.restore_energy(value, restored_reset)


class PowerCostTrackerPowerSensor(_PowerCostTrackerSensorBase):
    """Sensor som visar aktuell summerad totaleffekt i kW från valda effektsensorer."""

    _attr_translation_key = "total_power"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = PRECISION_POWER

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar sensorn för summerad totaleffekt i kW.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "total_power")

    @property
    def native_value(self) -> float | None:
        """Returnerar aktuell summerad totaleffekt i kW, eller None om alla källor är ogiltiga."""
        return self._coordinator.total_power_kw

    async def async_added_to_hass(self) -> None:
        """Prenumererar på koordinatorns uppdateringar när sensorn läggs till i HA."""
        await super().async_added_to_hass()
        self._subscribe_to_coordinator()


class _PowerCostTrackerSessionSensorBase(_PowerCostTrackerSensorBase, RestoreSensor):
    """Gemensam basklass för körningsspårarens ackumulerande sensorer."""

    _attr_state_class = SensorStateClass.TOTAL

    @property
    def last_reset(self) -> datetime:
        """Returnerar UTC-tidsstämpeln då aktuell eller senaste körning startade."""
        return self._coordinator.session_last_reset

    @callback
    def _session_common_attributes(self) -> dict[str, Any]:
        """Returnerar gemensamma attribut för en körningssensor."""
        return {
            ATTR_SESSION_ACTIVE: self._coordinator.session_active,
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
            ATTR_LAST_RESET: self._coordinator.session_last_reset.isoformat(),
        }


class PowerCostTrackerSessionDurationSensor(_PowerCostTrackerSessionSensorBase):
    """Sensor som visar hur länge pågående eller senaste körning har pågått i sekunder."""

    _attr_translation_key = "session_duration"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_suggested_display_precision = PRECISION_DURATION

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar sensorn för körningstid.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "session_duration")

    @property
    def native_value(self) -> float:
        """Returnerar körningstiden i sekunder."""
        return self._coordinator.session_duration_seconds

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar körningstid i minuter samt körningens status och tidsstämplar."""
        return {
            ATTR_DURATION_MINUTES: round(
                self._coordinator.session_duration_seconds / 60.0, 2
            ),
            **self._session_common_attributes(),
        }

    async def async_added_to_hass(self) -> None:
        """Återställer sparad körningstid vid uppstart och prenumererar på koordinatorn."""
        await super().async_added_to_hass()
        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        restored_value = _parse_restored_float(last_sensor_data, last_state)
        restored_reset = _parse_restored_last_reset(last_state)
        started_at = _parse_restored_datetime_attr(last_state, ATTR_SESSION_STARTED_AT)
        finished_at = _parse_restored_datetime_attr(
            last_state, ATTR_SESSION_FINISHED_AT
        )
        if any(
            item is not None
            for item in (restored_value, restored_reset, started_at, finished_at)
        ):
            self._coordinator.restore_session_duration(
                restored_value,
                restored_reset,
                started_at,
                finished_at,
            )

        self._subscribe_to_coordinator()


class PowerCostTrackerSessionEnergySensor(_PowerCostTrackerSessionSensorBase):
    """Sensor som visar energiförbrukning i kWh för pågående eller senaste körning."""

    _attr_translation_key = "session_energy"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = PRECISION_ENERGY

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar sensorn för körningens energiförbrukning.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "session_energy")

    @property
    def native_value(self) -> float:
        """Returnerar körningens energiförbrukning i kWh med full precision."""
        return self._coordinator.session_energy_kwh

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar körningens status och tidsstämplar."""
        return self._session_common_attributes()

    async def async_added_to_hass(self) -> None:
        """Återställer sparad körningsenergi vid uppstart och prenumererar på koordinatorn."""
        await super().async_added_to_hass()
        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        restored_value = _parse_restored_float(last_sensor_data, last_state)
        restored_reset = _parse_restored_last_reset(last_state)
        if restored_value is not None or restored_reset is not None:
            self._coordinator.restore_session_energy(restored_value, restored_reset)

        self._subscribe_to_coordinator()


class PowerCostTrackerSessionCostInclVatSensor(_PowerCostTrackerSessionSensorBase):
    """Sensor som visar körningens elkostnad inklusive 25 % moms i SEK."""

    _attr_translation_key = "session_cost_incl_vat"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_SEK
    _attr_suggested_display_precision = PRECISION_COST

    def __init__(self, entry: PowerCostTrackerConfigEntry) -> None:
        """Initierar sensorn för körningens kostnad inklusive 25 % moms.

        Parametrar:
            entry: Konfigurationsposten för den aktuella mätpunkten.
        """
        super().__init__(entry, "session_cost_incl_vat")

    @property
    def native_value(self) -> float | None:
        """Returnerar körningens kostnad inklusive 25 % moms i SEK med full precision."""
        return self._coordinator.session_cost_incl_vat_sek

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar körningskostnad exkl. moms samt status och tidsstämplar."""
        return {
            ATTR_SESSION_COST_EXCL_VAT_SEK: self._coordinator.session_cost_sek,
            **self._session_common_attributes(),
        }

    async def async_added_to_hass(self) -> None:
        """Återställer sparad körningskostnad vid uppstart och prenumererar på koordinatorn."""
        await super().async_added_to_hass()
        last_sensor_data = await self.async_get_last_sensor_data()
        last_state = await self.async_get_last_state()

        restored_value = _parse_restored_float(last_sensor_data, last_state)
        restored_excl = _parse_restored_float_attr(
            last_state, ATTR_SESSION_COST_EXCL_VAT_SEK
        )
        restored_reset = _parse_restored_last_reset(last_state)
        if any(
            item is not None for item in (restored_value, restored_excl, restored_reset)
        ):
            self._coordinator.restore_session_cost(
                restored_value, restored_excl, restored_reset
            )

        self._subscribe_to_coordinator()

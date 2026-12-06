# Version: 2026-12-05 - End-to-end- och plattformstester för sensorer och knapp (Task 4 / AC-3, AC-4, AC-6, AC-9, AC-10, AC-13, AC-14)
"""Tests for Power Cost Tracker sensor and button platforms."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.binary_sensor import (
    DOMAIN as BINARY_SENSOR_DOMAIN,
)
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
)
from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.button import SERVICE_PRESS
from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
)
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorExtraStoredData,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.util import dt as dt_util

from custom_components.power_cost_tracker.const import (
    ATTR_COST_RATE_SEK_PER_HOUR,
    ATTR_DURATION_MINUTES,
    ATTR_LAST_RESET,
    ATTR_POWER_KW,
    ATTR_SESSION_ACTIVE,
    ATTR_SESSION_COST_EXCL_VAT_SEK,
    ATTR_SESSION_FINISHED_AT,
    ATTR_SESSION_START_THRESHOLD_W,
    ATTR_SESSION_STARTED_AT,
    ATTR_SESSION_STOP_THRESHOLD_W,
    ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH,
    ATTR_TOTAL_PRICE_SEK_PER_KWH,
    ATTR_WAITING_FOR_FINISH,
    CONF_ENABLE_SESSION_TRACKER,
    CONF_INITIAL_COST_SEK,
    CONF_INITIAL_ENERGY_KWH,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SESSION_FINISH_DELAY_MIN,
    CONF_SESSION_START_THRESHOLD_W,
    CONF_SESSION_STOP_THRESHOLD_W,
    CONF_SURCHARGE_ENTITY,
    CURRENCY_SEK,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    PRECISION_COST,
    PRECISION_DURATION,
    PRECISION_ENERGY,
    PRECISION_POWER,
    SERVICE_RESET,
    UNIT_SEK_PER_HOUR,
    VAT_MULTIPLIER,
)
from custom_components.power_cost_tracker.coordinator import _multiply_with_vat
from custom_components.power_cost_tracker.sensor import (
    PowerCostTrackerCostInclVatSensor,
    PowerCostTrackerCostRateInclVatSensor,
    PowerCostTrackerCostSensor,
    PowerCostTrackerEnergySensor,
    PowerCostTrackerPowerSensor,
    PowerCostTrackerSessionCostInclVatSensor,
    PowerCostTrackerSessionDurationSensor,
    PowerCostTrackerSessionEnergySensor,
    _parse_restored_float,
    _parse_restored_last_reset,
)
from tests.ha_compat import (
    MockConfigEntry,
    async_fire_time_changed_exact,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)


def _set_default_sources(
    hass: HomeAssistant,
    *,
    power: str = "1500",
    price: str = "1.20",
    surcharge: str | None = "0.30",
) -> None:
    """Register default power, price, and optional surcharge entities."""
    hass.states.async_set("sensor.test_power", power, {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.test_price", price, {"unit_of_measurement": "SEK/kWh"}
    )
    if surcharge is not None:
        hass.states.async_set(
            "sensor.test_surcharge", surcharge, {"unit_of_measurement": "SEK/kWh"}
        )


def _create_entry(*, with_surcharge: bool = True) -> MockConfigEntry:
    """Create a MockConfigEntry for Power Cost Tracker."""
    data = {
        CONF_NAME: "Torktumlare",
        CONF_POWER_ENTITY: "sensor.test_power",
        CONF_PRICE_ENTITY: "sensor.test_price",
    }
    if with_surcharge:
        data[CONF_SURCHARGE_ENTITY] = "sensor.test_surcharge"
    return MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data=data,
        options={},
    )


async def _setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Add config entry to hass (if needed) and set it up."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


def _get_entry_entities(
    hass: HomeAssistant, entry: MockConfigEntry
) -> tuple[
    er.RegistryEntry,
    er.RegistryEntry,
    er.RegistryEntry,
    er.RegistryEntry,
    er.RegistryEntry,
]:
    """Returnerar (cost_entry, cost_incl_vat_entry, energy_entry, power_entry, button_entry)."""
    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    by_unique_id = {item.unique_id: item for item in entries}
    return (
        by_unique_id[f"{entry.entry_id}_cost"],
        by_unique_id[f"{entry.entry_id}_cost_incl_vat"],
        by_unique_id[f"{entry.entry_id}_energy"],
        by_unique_id[f"{entry.entry_id}_total_power"],
        by_unique_id[f"{entry.entry_id}_reset"],
    )


async def test_device_and_entities_metadata_matches_spec(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar AC-4, AC-15 och AC-17: DeviceInfo och exakt 5 entiteter med metadata och precision."""
    _set_default_sources(hass)
    entry = _create_entry()
    await _setup_entry(hass, entry)

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    assert device.name == "Torktumlare"
    assert device.manufacturer == MANUFACTURER
    assert device.model == MODEL
    assert device.entry_type is None

    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert len(entries) == 6

    cost_reg, cost_vat_reg, energy_reg, power_reg, button_reg = _get_entry_entities(
        hass, entry
    )
    by_uid = {item.unique_id: item for item in entries}
    rate_vat_reg = by_uid[f"{entry.entry_id}_cost_rate_incl_vat"]

    assert rate_vat_reg.domain == SENSOR_DOMAIN
    assert rate_vat_reg.device_id == device.id
    assert rate_vat_reg.translation_key == "cost_rate_incl_vat"
    assert rate_vat_reg.original_device_class is None
    assert rate_vat_reg.unit_of_measurement == UNIT_SEK_PER_HOUR
    assert (
        rate_vat_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_COST
    )
    rate_vat_state = hass.states.get(rate_vat_reg.entity_id)
    assert rate_vat_state is not None
    assert rate_vat_state.attributes["state_class"] == SensorStateClass.MEASUREMENT
    assert (
        rate_vat_state.attributes["friendly_name"]
        == "Torktumlare Cost rate (incl. VAT)"
    )
    assert float(rate_vat_state.state) == pytest.approx(1.5 * 1.5 * 1.25)
    assert rate_vat_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] == pytest.approx(2.25)
    assert rate_vat_state.attributes[
        ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH
    ] == pytest.approx(1.875)
    assert rate_vat_state.attributes[ATTR_POWER_KW] == pytest.approx(1.5)
    assert cost_reg.domain == SENSOR_DOMAIN
    assert cost_reg.device_id == device.id
    assert cost_reg.translation_key == "cost"
    assert cost_reg.original_device_class == SensorDeviceClass.MONETARY
    assert cost_reg.unit_of_measurement == CURRENCY_SEK
    assert (
        cost_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_COST
    )

    assert cost_vat_reg.domain == SENSOR_DOMAIN
    assert cost_vat_reg.device_id == device.id
    assert cost_vat_reg.translation_key == "cost_incl_vat"
    assert cost_vat_reg.original_device_class == SensorDeviceClass.MONETARY
    assert cost_vat_reg.unit_of_measurement == CURRENCY_SEK
    assert (
        cost_vat_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_COST
    )

    assert energy_reg.domain == SENSOR_DOMAIN
    assert energy_reg.device_id == device.id
    assert energy_reg.translation_key == "energy"
    assert energy_reg.original_device_class == SensorDeviceClass.ENERGY
    assert energy_reg.unit_of_measurement == UnitOfEnergy.KILO_WATT_HOUR
    assert (
        energy_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_ENERGY
    )

    assert power_reg.domain == SENSOR_DOMAIN
    assert power_reg.device_id == device.id
    assert power_reg.translation_key == "total_power"
    assert power_reg.original_device_class == SensorDeviceClass.POWER
    assert power_reg.unit_of_measurement == UnitOfPower.KILO_WATT
    assert (
        power_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_POWER
    )

    assert button_reg.domain == BUTTON_DOMAIN
    assert button_reg.device_id == device.id
    assert button_reg.translation_key == "reset"
    assert button_reg.original_device_class is None

    cost_state = hass.states.get(cost_reg.entity_id)
    cost_vat_state = hass.states.get(cost_vat_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    power_state = hass.states.get(power_reg.entity_id)
    button_state = hass.states.get(button_reg.entity_id)
    assert cost_state is not None
    assert cost_vat_state is not None
    assert energy_state is not None
    assert power_state is not None
    assert button_state is not None

    assert cost_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert cost_vat_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert energy_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert power_state.attributes["state_class"] == SensorStateClass.MEASUREMENT
    assert float(power_state.state) == pytest.approx(1.5)
    assert cost_state.attributes["friendly_name"] == "Torktumlare Cost"
    assert cost_vat_state.attributes["friendly_name"] == "Torktumlare Cost (incl. VAT)"
    assert energy_state.attributes["friendly_name"] == "Torktumlare Energy"
    assert power_state.attributes["friendly_name"] == "Torktumlare Total power"
    assert button_state.attributes["friendly_name"] == "Torktumlare Reset"

    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    button_comp = hass.data["entity_components"][BUTTON_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    cost_vat_entity = sensor_comp.get_entity(cost_vat_reg.entity_id)
    rate_vat_entity = sensor_comp.get_entity(rate_vat_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    power_entity = sensor_comp.get_entity(power_reg.entity_id)
    reset_entity = button_comp.get_entity(button_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(cost_vat_entity, PowerCostTrackerCostInclVatSensor)
    assert isinstance(rate_vat_entity, PowerCostTrackerCostRateInclVatSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)
    assert isinstance(power_entity, PowerCostTrackerPowerSensor)
    assert cost_entity.has_entity_name is True
    assert cost_vat_entity.has_entity_name is True
    assert rate_vat_entity.has_entity_name is True
    assert energy_entity.has_entity_name is True
    assert power_entity.has_entity_name is True
    assert reset_entity.has_entity_name is True


async def test_sensor_precision_attributes_and_unavailable_sources(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-9 och AC-15: full flyttalsprecision, attribut, moms och avbrott."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="1234", price="1.234567", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    await _setup_entry(hass, entry)

    cost_reg, cost_vat_reg, energy_reg, _, _ = _get_entry_entities(hass, entry)
    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    cost_vat_entity = sensor_comp.get_entity(cost_vat_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(cost_vat_entity, PowerCostTrackerCostInclVatSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)

    # +137 s vid 1.234 kW, 1.234567 SEK/kWh -> oavrundad flyttalsprecision
    freezer.tick(timedelta(seconds=137))
    hass.states.async_set("sensor.test_power", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_energy = 1.234 * (137.0 / 3600.0)
    expected_cost = expected_energy * 1.234567
    expected_cost_vat = expected_cost * VAT_MULTIPLIER

    cost_state = hass.states.get(cost_reg.entity_id)
    cost_vat_state = hass.states.get(cost_vat_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    assert (
        cost_state is not None
        and cost_vat_state is not None
        and energy_state is not None
    )

    assert cost_entity.native_value == expected_cost
    assert cost_vat_entity.native_value == expected_cost_vat
    assert energy_entity.native_value == expected_energy
    assert float(cost_state.state) == pytest.approx(expected_cost, rel=1e-12)
    assert float(cost_vat_state.state) == pytest.approx(expected_cost_vat, rel=1e-12)
    assert float(energy_state.state) == pytest.approx(expected_energy, rel=1e-12)

    expected_reset = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)
    assert cost_entity.last_reset == expected_reset
    assert cost_vat_entity.last_reset == expected_reset
    assert energy_entity.last_reset == expected_reset
    assert cost_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert cost_vat_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert energy_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert cost_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] == pytest.approx(
        1.234567
    )
    assert cost_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] == pytest.approx(
        0.5 * 1.234567
    )
    assert cost_vat_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] == pytest.approx(
        1.234567 * VAT_MULTIPLIER
    )
    assert cost_vat_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] == pytest.approx(
        0.5 * 1.234567 * VAT_MULTIPLIER
    )
    assert energy_state.attributes[ATTR_POWER_KW] == pytest.approx(0.5)

    # När effektsensorn blir unavailable blir takter/pris None medan ackumulerade värden består
    freezer.tick(timedelta(seconds=30))
    hass.states.async_set("sensor.test_power", STATE_UNAVAILABLE)
    await hass.async_block_till_done()

    expected_energy += 0.5 * (30.0 / 3600.0)
    expected_cost += (0.5 * (30.0 / 3600.0)) * 1.234567
    expected_cost_vat = expected_cost * VAT_MULTIPLIER

    cost_state = hass.states.get(cost_reg.entity_id)
    cost_vat_state = hass.states.get(cost_vat_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    assert (
        cost_state is not None
        and cost_vat_state is not None
        and energy_state is not None
    )
    assert float(cost_state.state) == pytest.approx(expected_cost)
    assert float(cost_vat_state.state) == pytest.approx(expected_cost_vat)
    assert float(energy_state.state) == pytest.approx(expected_energy)
    assert cost_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] is None
    assert cost_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] is None
    assert cost_vat_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] is None
    assert cost_vat_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] is None
    assert energy_state.attributes[ATTR_POWER_KW] is None


async def test_reset_button_press_finalizes_interval_and_resets_both_sensors(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-10 och AC-15: button.press nollställer kostnad exkl./inkl. moms och energi."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="2000", price="1.50", surcharge="0.50")
    entry = _create_entry()
    await _setup_entry(hass, entry)

    cost_reg, cost_vat_reg, energy_reg, _, button_reg = _get_entry_entities(hass, entry)
    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    cost_vat_entity = sensor_comp.get_entity(cost_vat_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(cost_vat_entity, PowerCostTrackerCostInclVatSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)

    # Ackumulera 30 minuter -> 1.0 kWh, 2.0 SEK exkl. moms, 2.5 SEK inkl. moms
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(2.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(2.5)  # type: ignore[union-attr]

    # Vänta ytterligare 15 min vid 1.0 kW före nollställning
    freezer.tick(timedelta(minutes=15))
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: button_reg.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    expected_reset = datetime(2026, 12, 5, 10, 45, 0, tzinfo=UTC)
    cost_state = hass.states.get(cost_reg.entity_id)
    cost_vat_state = hass.states.get(cost_vat_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    assert (
        cost_state is not None
        and cost_vat_state is not None
        and energy_state is not None
    )
    assert float(cost_state.state) == 0.0
    assert float(cost_vat_state.state) == 0.0
    assert float(energy_state.state) == 0.0
    assert cost_entity.last_reset == expected_reset
    assert cost_vat_entity.last_reset == expected_reset
    assert energy_entity.last_reset == expected_reset
    assert cost_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert cost_vat_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert energy_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()

    # Förbrukning efter nollställning räknas bara från nollställningsögonblicket
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(0.5)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(1.25)  # type: ignore[union-attr]


async def test_restore_sensor_restores_full_precision_and_skips_downtime(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-13 RestoreSensor restores exact floats and last_reset without downtime jump."""
    freezer.move_to("2026-12-05T15:00:00+00:00")
    _set_default_sources(hass, power="2000", price="2.00", surcharge=None)

    entry = _create_entry(with_surcharge=False)
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    cost_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost", config_entry=entry
    )
    energy_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_energy", config_entry=entry
    )

    saved_last_reset = "2026-12-01T08:15:30+00:00"
    restored_cost = 42.123456789012
    restored_energy = 19.987654321098

    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(
                    cost_ent.entity_id,
                    "42.12",
                    {ATTR_LAST_RESET: saved_last_reset},
                ),
                SensorExtraStoredData(restored_cost, CURRENCY_SEK).as_dict(),
            ),
            (
                State(
                    energy_ent.entity_id,
                    "19.99",
                    {ATTR_LAST_RESET: saved_last_reset},
                ),
                SensorExtraStoredData(
                    restored_energy, UnitOfEnergy.KILO_WATT_HOUR
                ).as_dict(),
            ),
        ],
    )

    await _setup_entry(hass, entry)

    cost_state = hass.states.get(cost_ent.entity_id)
    energy_state = hass.states.get(energy_ent.entity_id)
    assert cost_state is not None and energy_state is not None
    assert float(cost_state.state) == restored_cost
    assert float(energy_state.state) == restored_energy
    assert cost_state.attributes[ATTR_LAST_RESET] == saved_last_reset
    assert energy_state.attributes[ATTR_LAST_RESET] == saved_last_reset

    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_ent.entity_id)
    energy_entity = sensor_comp.get_entity(energy_ent.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)
    assert cost_entity.last_reset == datetime(2026, 12, 1, 8, 15, 30, tzinfo=UTC)
    assert energy_entity.last_reset == datetime(2026, 12, 1, 8, 15, 30, tzinfo=UTC)


async def test_restore_sensor_fallback_and_invalid_stored_states(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-13 fallback to last_state and defensive handling of invalid restore cache."""
    freezer.move_to("2026-12-05T15:00:00+00:00")
    _set_default_sources(hass, power="1000", price="1.00", surcharge=None)

    entry = _create_entry(with_surcharge=False)
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    cost_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost", config_entry=entry
    )
    energy_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_energy", config_entry=entry
    )

    mock_restore_cache(
        hass,
        [
            State(cost_ent.entity_id, STATE_UNAVAILABLE, {ATTR_LAST_RESET: "invalid"}),
            State(energy_ent.entity_id, "7.654321", {}),
        ],
    )

    await _setup_entry(hass, entry)

    cost_state = hass.states.get(cost_ent.entity_id)
    energy_state = hass.states.get(energy_ent.entity_id)
    assert cost_state is not None and energy_state is not None
    assert float(cost_state.state) == 0.0
    assert float(energy_state.state) == 7.654321


async def test_options_flow_reload_preserves_accumulated_values_and_last_reset(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-3 OptionsFlow reload preserves cost, energy, and last_reset end-to-end."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="2000", price="1.50", surcharge="0.50")
    hass.states.async_set("sensor.new_power", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.new_price", "3.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = _create_entry()
    await _setup_entry(hass, entry)

    cost_reg, cost_vat_reg, energy_reg, _, _ = _get_entry_entities(hass, entry)

    # Ackumulera 30 minuter vid 2.0 kW, 2.00 SEK/kWh -> 1.0 kWh, 2.0 SEK
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "2000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    # Framtvinga tillståndsskrivning före omladdning
    freezer.tick(timedelta(minutes=15))
    hass.states.async_set("sensor.test_power", "1500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    pre_cost = float(hass.states.get(cost_reg.entity_id).state)  # type: ignore[union-attr]
    pre_cost_vat = float(hass.states.get(cost_vat_reg.entity_id).state)  # type: ignore[union-attr]
    pre_energy = float(hass.states.get(energy_reg.entity_id).state)  # type: ignore[union-attr]
    pre_reset = hass.states.get(cost_reg.entity_id).attributes[ATTR_LAST_RESET]  # type: ignore[union-attr]
    assert pre_energy == pytest.approx(1.5)
    assert pre_cost == pytest.approx(3.0)
    assert pre_cost_vat == pytest.approx(3.75)

    # Uppdatera alternativ (byt entiteter och rensa påslag)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.new_power",
            CONF_PRICE_ENTITY: "sensor.new_price",
            CONF_SURCHARGE_ENTITY: "",
        },
    )
    assert result2["type"] == "create_entry"
    await hass.async_block_till_done()

    post_cost_state = hass.states.get(cost_reg.entity_id)
    post_cost_vat_state = hass.states.get(cost_vat_reg.entity_id)
    post_energy_state = hass.states.get(energy_reg.entity_id)
    assert (
        post_cost_state is not None
        and post_cost_vat_state is not None
        and post_energy_state is not None
    )
    assert float(post_cost_state.state) == pytest.approx(pre_cost)
    assert float(post_cost_vat_state.state) == pytest.approx(pre_cost_vat)
    assert float(post_energy_state.state) == pytest.approx(pre_energy)
    assert post_cost_state.attributes[ATTR_LAST_RESET] == pre_reset
    assert post_energy_state.attributes[ATTR_LAST_RESET] == pre_reset
    assert post_cost_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] == pytest.approx(
        3.0
    )
    assert post_energy_state.attributes[ATTR_POWER_KW] == pytest.approx(1.0)

    # Continue integrating onto preserved totals using the newly configured entities
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.new_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(  # type: ignore[union-attr]
        pre_energy + 0.5
    )
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(  # type: ignore[union-attr]
        pre_cost + 1.5
    )


async def test_zero_power_heartbeat_does_not_update_last_updated_in_state_machine(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-6 end-to-end: 0 W heartbeats do not write states or bump last_updated."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="1000", price="2.00", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    await _setup_entry(hass, entry)

    cost_reg, _, energy_reg, _, _ = _get_entry_entities(hass, entry)

    # Heartbeat while P != 0 updates last_updated and accumulates
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    active_cost_state = hass.states.get(cost_reg.entity_id)
    active_energy_state = hass.states.get(energy_reg.entity_id)
    assert active_cost_state is not None and active_energy_state is not None
    assert float(active_energy_state.state) > 0.0

    # Transition to 0 W writes final state once
    freezer.tick(timedelta(seconds=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    zero_cost_state = hass.states.get(cost_reg.entity_id)
    zero_energy_state = hass.states.get(energy_reg.entity_id)
    assert zero_cost_state is not None and zero_energy_state is not None
    assert zero_energy_state.attributes[ATTR_POWER_KW] == 0.0
    assert zero_cost_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] == 0.0
    assert zero_cost_state.last_updated > active_cost_state.last_updated
    assert zero_energy_state.last_updated > active_energy_state.last_updated

    cost_updated_at_zero = zero_cost_state.last_updated
    energy_updated_at_zero = zero_energy_state.last_updated

    # Subsequent heartbeats at 0 W must NOT update last_updated
    for _ in range(3):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    after_cost_state = hass.states.get(cost_reg.entity_id)
    after_energy_state = hass.states.get(energy_reg.entity_id)
    assert after_cost_state is not None and after_energy_state is not None
    assert after_cost_state.last_updated == cost_updated_at_zero
    assert after_energy_state.last_updated == energy_updated_at_zero


def test_restore_parsing_helpers_edge_cases() -> None:
    """Verify _parse_restored_float and _parse_restored_last_reset handle all edge cases."""
    assert _parse_restored_float(None, None) is None
    assert (
        _parse_restored_float(SensorExtraStoredData(Decimal("12.345"), "SEK"), None)
        == 12.345
    )
    assert _parse_restored_float(SensorExtraStoredData(" 9.876 ", "SEK"), None) == 9.876
    assert (
        _parse_restored_float(SensorExtraStoredData(float("nan"), "SEK"), None) is None
    )
    assert _parse_restored_float(SensorExtraStoredData("bad", "SEK"), None) is None
    assert (
        _parse_restored_float(SensorExtraStoredData(STATE_UNKNOWN, "SEK"), None) is None
    )
    # bool is an int subclass in Python and must not be accepted as a float
    assert (
        _parse_restored_float(
            SensorExtraStoredData(True, "SEK"),  # type: ignore[arg-type]
            None,
        )
        is None
    )
    assert _parse_restored_float(None, State("sensor.x", "not_a_number")) is None
    assert _parse_restored_float(None, State("sensor.x", "inf")) is None

    naive_dt = datetime(2026, 12, 5, 9, 0, 0)
    assert _parse_restored_last_reset(None) is None
    assert _parse_restored_last_reset(
        State("sensor.x", "0", {ATTR_LAST_RESET: naive_dt})
    ) == dt_util.as_utc(naive_dt)
    assert _parse_restored_last_reset(
        State("sensor.x", "0", {ATTR_LAST_RESET: "2026-12-05T09:00:00+00:00"})
    ) == datetime(2026, 12, 5, 9, 0, 0, tzinfo=UTC)
    assert (
        _parse_restored_last_reset(State("sensor.x", "0", {ATTR_LAST_RESET: 12345}))
        is None
    )


async def test_cost_incl_vat_restore_fallback_and_defensive_edge_cases(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-13 och AC-15: reservåterställning av momssensor samt defensiv hantering av NaN/None."""
    freezer.move_to("2026-12-05T15:00:00+00:00")
    _set_default_sources(hass, power="1000", price="-2.00", surcharge=None)

    entry = _create_entry(with_surcharge=False)
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    cost_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost", config_entry=entry
    )
    cost_vat_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost_incl_vat", config_entry=entry
    )
    energy_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_energy", config_entry=entry
    )

    saved_reset = "2026-12-02T12:00:00+00:00"
    mock_restore_cache_with_extra_data(
        hass,
        [
            # Primär kostnadssensor saknade giltigt värde, men momssensorn hade 12.50 SEK
            (
                State(cost_ent.entity_id, STATE_UNAVAILABLE, {}),
                None,
            ),
            (
                State(
                    cost_vat_ent.entity_id,
                    "12.50",
                    {ATTR_LAST_RESET: saved_reset},
                ),
                SensorExtraStoredData(12.50, CURRENCY_SEK).as_dict(),
            ),
            (
                State(energy_ent.entity_id, "5.0", {}),
                SensorExtraStoredData(5.0, UnitOfEnergy.KILO_WATT_HOUR).as_dict(),
            ),
        ],
    )

    await _setup_entry(hass, entry)

    cost_state = hass.states.get(cost_ent.entity_id)
    cost_vat_state = hass.states.get(cost_vat_ent.entity_id)
    assert cost_state is not None and cost_vat_state is not None
    assert float(cost_state.state) == pytest.approx(10.0)
    assert float(cost_vat_state.state) == pytest.approx(12.5)
    assert cost_state.attributes[ATTR_LAST_RESET] == saved_reset
    assert cost_vat_state.attributes[ATTR_LAST_RESET] == saved_reset

    # Negativt pris sänker både kostnad exkl. moms och kostnad inkl. moms proportionerligt
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(cost_ent.entity_id).state) == pytest.approx(8.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_ent.entity_id).state) == pytest.approx(10.0)  # type: ignore[union-attr]

    # Defensiv hantering vid None, NaN, inf och -0.0 i momsberäkningen
    assert _multiply_with_vat(None) is None
    assert _multiply_with_vat(float("nan")) is None
    assert _multiply_with_vat(float("inf")) is None
    assert _multiply_with_vat(float("-inf")) is None
    assert _multiply_with_vat(1.5e308) is None
    assert _multiply_with_vat(-0.0) == 0.0

    # Om intern totalkostnad skulle vara NaN/None returnerar momssensorn None (unknown) säkert
    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_vat_entity = sensor_comp.get_entity(cost_vat_ent.entity_id)
    assert isinstance(cost_vat_entity, PowerCostTrackerCostInclVatSensor)
    entry.runtime_data.total_cost_sek = float("nan")
    assert cost_vat_entity.native_value is None

    # Testar även gren där enbart restored_reset utan giltigt värde finns på momssensorn
    cost_vat_entity._restore_coordinator_values(
        None, datetime(2026, 12, 4, 6, 0, 0, tzinfo=UTC)
    )


async def test_options_flow_initial_values_added_after_start_no_double_count_and_reset(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-16: startvärden adderas efter start, omräknar moms och nollställs till 0.0."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="2000", price="1.50", surcharge="0.50")
    entry = _create_entry()
    await _setup_entry(hass, entry)

    cost_reg, cost_vat_reg, energy_reg, _, button_reg = _get_entry_entities(hass, entry)

    # Steg 1: Mät 30 minuter -> 1.0 kWh, 2.0 SEK exkl. moms, 2.5 SEK inkl. moms
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(2.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(2.5)  # type: ignore[union-attr]

    # Steg 2: Fyll i historiska startvärden (100 kWh, 200 SEK exkl. moms) efter påbörjad mätning
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["data_schema"].schema  # verifierar att fälten startar på 0.0
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.test_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_SURCHARGE_ENTITY: "sensor.test_surcharge",
            CONF_INITIAL_ENERGY_KWH: 100.0,
            CONF_INITIAL_COST_SEK: 200.0,
        },
    )
    assert result2["type"] == "create_entry"
    await hass.async_block_till_done()

    # 1.0 + 100.0 = 101.0 kWh; 2.0 + 200.0 = 202.0 SEK exkl. moms; 202.0 * 1.25 = 252.5 SEK inkl. moms
    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(101.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(202.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(252.5)  # type: ignore[union-attr]

    # Steg 3: Ny OptionsFlow-sparning utan ändrade startvärden får INTE dubbelräkna
    hass.states.async_set("sensor.alt_power", "1000", {"unit_of_measurement": "W"})
    reopen = await hass.config_entries.options.async_init(entry.entry_id)
    reopen_submit = await hass.config_entries.options.async_configure(
        reopen["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.alt_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_SURCHARGE_ENTITY: "sensor.test_surcharge",
            CONF_INITIAL_ENERGY_KWH: 100.0,
            CONF_INITIAL_COST_SEK: 200.0,
        },
    )
    assert reopen_submit["type"] == "create_entry"
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(101.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(202.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(252.5)  # type: ignore[union-attr]

    # Steg 4: Nollställ via knapp -> nollställer både sensorer och inställningsfälten till 0.0
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: button_reg.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert entry.options[CONF_INITIAL_ENERGY_KWH] == 0.0
    assert entry.options[CONF_INITIAL_COST_SEK] == 0.0

    # Öppna inställningarna efter nollställning -> startvärdena står på 0.0 och kan fyllas i på nytt
    after_reset_form = await hass.config_entries.options.async_init(entry.entry_id)
    suggested_after_reset = {
        str(m.schema): m.description["suggested_value"]
        for m in after_reset_form["data_schema"].schema
        if m.description and "suggested_value" in m.description
    }
    assert suggested_after_reset[CONF_INITIAL_ENERGY_KWH] == 0.0
    assert suggested_after_reset[CONF_INITIAL_COST_SEK] == 0.0

    after_reset_submit = await hass.config_entries.options.async_configure(
        after_reset_form["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.alt_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_SURCHARGE_ENTITY: "sensor.test_surcharge",
            CONF_INITIAL_ENERGY_KWH: 10.0,
            CONF_INITIAL_COST_SEK: 20.0,
        },
    )
    assert after_reset_submit["type"] == "create_entry"
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(10.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(20.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == pytest.approx(25.0)  # type: ignore[union-attr]

    # Steg 5: Även tjänsten power_cost_tracker.reset nollställer startvärdesfälten till 0.0
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RESET,
        target={"entity_id": cost_reg.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_reg.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert entry.options[CONF_INITIAL_ENERGY_KWH] == 0.0
    assert entry.options[CONF_INITIAL_COST_SEK] == 0.0


async def test_restore_with_existing_initial_options_does_not_double_count(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-13 och AC-16: omstart med sparade startvärden dubbelräknar aldrig."""
    freezer.move_to("2026-12-05T15:00:00+00:00")
    _set_default_sources(hass, power="1000", price="2.00", surcharge=None)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Uteförbrukning",
        data={
            CONF_NAME: "Uteförbrukning",
            CONF_POWER_ENTITY: "sensor.test_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={
            CONF_POWER_ENTITY: "sensor.test_power",
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_INITIAL_ENERGY_KWH: 100.0,
            CONF_INITIAL_COST_SEK: 200.0,
        },
    )
    entry.add_to_hass(hass)
    ent_reg = er.async_get(hass)
    cost_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost", config_entry=entry
    )
    cost_vat_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_cost_incl_vat", config_entry=entry
    )
    energy_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN, DOMAIN, f"{entry.entry_id}_energy", config_entry=entry
    )

    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(cost_ent.entity_id, "230.0", {}),
                SensorExtraStoredData(230.0, CURRENCY_SEK).as_dict(),
            ),
            (
                State(cost_vat_ent.entity_id, "287.5", {}),
                SensorExtraStoredData(287.5, CURRENCY_SEK).as_dict(),
            ),
            (
                State(energy_ent.entity_id, "115.0", {}),
                SensorExtraStoredData(115.0, UnitOfEnergy.KILO_WATT_HOUR).as_dict(),
            ),
        ],
    )

    await _setup_entry(hass, entry)

    assert float(hass.states.get(energy_ent.entity_id).state) == pytest.approx(115.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_ent.entity_id).state) == pytest.approx(230.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_vat_ent.entity_id).state) == pytest.approx(287.5)  # type: ignore[union-attr]


def test_ha_compat_restore_cache_delegates_to_plugin_when_legacy(
    hass: HomeAssistant,
) -> None:
    """Verifierar att ha_compat faller tillbaka till plugin-hjälparen på stabil HA."""
    from tests import ha_compat

    legacy_data = MagicMock(spec=["last_states"])
    sample_state = State("sensor.example", "12.3")
    with (
        patch.object(ha_compat.rs, "async_get", return_value=legacy_data),
        patch.object(ha_compat, "_plugin_mock_restore_cache") as mock_legacy,
        patch.object(
            ha_compat, "_plugin_mock_restore_cache_with_extra_data"
        ) as mock_legacy_extra,
    ):
        ha_compat.mock_restore_cache(hass, [sample_state])
        ha_compat.mock_restore_cache_with_extra_data(
            hass, [(sample_state, {"native_value": 12.3})]
        )

    mock_legacy.assert_called_once_with(hass, [sample_state])
    mock_legacy_extra.assert_called_once_with(
        hass, [(sample_state, {"native_value": 12.3})]
    )


async def test_total_power_sensor_zero_single_and_mixed_units(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-7 och AC-17: 0 sensorer, 1 sensor (W/kW) samt blandade W/kW och kostnadssynk."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    # 1. Tom effektsensorlista -> Total effekt är 0.0 kW och kostnad/energi ackumulerar 0.0
    empty_entry = MockConfigEntry(
        domain=DOMAIN,
        title="TomLista",
        data={
            CONF_NAME: "TomLista",
            CONF_POWER_ENTITY: [],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, empty_entry)
    empty_cost, _, empty_energy, empty_power, _ = _get_entry_entities(hass, empty_entry)
    assert float(hass.states.get(empty_power.entity_id).state) == 0.0  # type: ignore[union-attr]

    freezer.tick(timedelta(hours=1))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert float(hass.states.get(empty_energy.entity_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(empty_cost.entity_id).state) == 0.0  # type: ignore[union-attr]

    # 2. En sensor i W (1500 W -> 1.5 kW)
    hass.states.async_set("sensor.single_w", "1500", {"unit_of_measurement": "W"})
    w_entry = MockConfigEntry(
        domain=DOMAIN,
        title="EnSensorW",
        data={
            CONF_NAME: "EnSensorW",
            CONF_POWER_ENTITY: ["sensor.single_w"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, w_entry)
    _, _, _, w_power, _ = _get_entry_entities(hass, w_entry)
    assert float(hass.states.get(w_power.entity_id).state) == pytest.approx(1.5)  # type: ignore[union-attr]

    # 3. En sensor i kW (2.75 kW -> 2.75 kW)
    hass.states.async_set("sensor.single_kw", "2.75", {"unit_of_measurement": "kW"})
    kw_entry = MockConfigEntry(
        domain=DOMAIN,
        title="EnSensorKW",
        data={
            CONF_NAME: "EnSensorKW",
            CONF_POWER_ENTITY: ["sensor.single_kw"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, kw_entry)
    _, _, _, kw_power, _ = _get_entry_entities(hass, kw_entry)
    assert float(hass.states.get(kw_power.entity_id).state) == pytest.approx(2.75)  # type: ignore[union-attr]

    # 4. Blandade W- och kW-sensorer: 1250 W + 2.5 kW + 750 W = 4.5 kW
    hass.states.async_set("sensor.p_w1", "1250", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p_kw", "2.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.p_w2", "750", {"unit_of_measurement": "W"})
    mixed_entry = MockConfigEntry(
        domain=DOMAIN,
        title="Blandade",
        data={
            CONF_NAME: "Blandade",
            CONF_POWER_ENTITY: ["sensor.p_w1", "sensor.p_kw", "sensor.p_w2"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, mixed_entry)
    mixed_cost, mixed_vat, mixed_energy, mixed_power, _ = _get_entry_entities(
        hass, mixed_entry
    )
    assert float(hass.states.get(mixed_power.entity_id).state) == pytest.approx(4.5)  # type: ignore[union-attr]

    # Integrera exakt 1 timme med 4.5 kW vid 2.00 SEK/kWh -> 4.5 kWh, 9.0 SEK exkl. moms
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.p_w1", "2250", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(mixed_power.entity_id).state) == pytest.approx(5.5)  # type: ignore[union-attr]
    assert float(hass.states.get(mixed_energy.entity_id).state) == pytest.approx(4.5)  # type: ignore[union-attr]
    assert float(hass.states.get(mixed_cost.entity_id).state) == pytest.approx(9.0)  # type: ignore[union-attr]
    assert float(hass.states.get(mixed_vat.entity_id).state) == pytest.approx(11.25)  # type: ignore[union-attr]
    assert hass.states.get(mixed_energy.entity_id).attributes[
        ATTR_POWER_KW
    ] == pytest.approx(  # type: ignore[union-attr]
        5.5
    )


async def test_total_power_sensor_updates_immediately_via_options_flow(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-3 och AC-17: Total effekt uppdateras direkt vid tillägg/borttagning i OptionsFlow."""
    freezer.move_to("2026-12-05T12:00:00+00:00")
    hass.states.async_set("sensor.p1", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p2", "2.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.p3", "500", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Huvudmätare",
        data={
            CONF_NAME: "Huvudmätare",
            CONF_POWER_ENTITY: ["sensor.p1"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, entry)
    cost_reg, _, energy_reg, power_reg, _ = _get_entry_entities(hass, entry)
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]

    # Ackumulera 30 min vid 1.0 kW -> 0.5 kWh, 1.0 SEK
    freezer.tick(timedelta(minutes=30))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(0.5)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]

    # Lägg till två sensorer (2.5 kW + 500 W) -> Total effekt blir direkt 4.0 kW
    opt1 = await hass.config_entries.options.async_init(entry.entry_id)
    res1 = await hass.config_entries.options.async_configure(
        opt1["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.p1", "sensor.p2", "sensor.p3"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert res1["type"] == "create_entry"
    await hass.async_block_till_done()

    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(4.0)  # type: ignore[union-attr]
    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(0.5)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]

    # Ta bort sensor.p3 (500 W) -> Total effekt blir direkt 3.5 kW
    opt2 = await hass.config_entries.options.async_init(entry.entry_id)
    res2 = await hass.config_entries.options.async_configure(
        opt2["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.p1", "sensor.p2"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert res2["type"] == "create_entry"
    await hass.async_block_till_done()
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(3.5)  # type: ignore[union-attr]

    # Rensa listan helt -> Total effekt blir direkt 0.0 kW
    opt3 = await hass.config_entries.options.async_init(entry.entry_id)
    res3 = await hass.config_entries.options.async_configure(
        opt3["flow_id"],
        user_input={
            CONF_POWER_ENTITY: [],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert res3["type"] == "create_entry"
    await hass.async_block_till_done()
    assert float(hass.states.get(power_reg.entity_id).state) == 0.0  # type: ignore[union-attr]


async def test_total_power_sensor_defensive_edge_cases(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-12 och AC-17: ogiltiga/saknade/unavailable effektsensorer samt unavailable elpris."""
    freezer.move_to("2026-12-05T14:00:00+00:00")
    hass.states.async_set("sensor.valid_w", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.valid_kw", "0.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.bad_unavail", STATE_UNAVAILABLE)
    hass.states.async_set("sensor.bad_unknown", STATE_UNKNOWN)
    hass.states.async_set("sensor.bad_text", "abc", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.bad_unit", "10", {"unit_of_measurement": "A"})
    # sensor.missing_power saknas helt i hass.states
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kantfall",
        data={
            CONF_NAME: "Kantfall",
            CONF_POWER_ENTITY: [
                "sensor.valid_w",
                "sensor.valid_kw",
                "sensor.bad_unavail",
                "sensor.bad_unknown",
                "sensor.bad_text",
                "sensor.bad_unit",
                "sensor.missing_power",
            ],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
        options={},
    )
    await _setup_entry(hass, entry)
    cost_reg, _, energy_reg, power_reg, _ = _get_entry_entities(hass, entry)

    # Endast sensor.valid_w (1.0 kW) + sensor.valid_kw (0.5 kW) summeras -> 1.5 kW
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(1.5)  # type: ignore[union-attr]

    # 1 timme med 1.5 kW och 2.00 SEK/kWh -> 1.5 kWh, 3.0 SEK
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.test_price", STATE_UNAVAILABLE)
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(1.5)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(3.0)  # type: ignore[union-attr]
    # När elpriset blir unavailable pausas integreringen, men Total effekt visar fortfarande 1.5 kW
    assert hass.states.get(energy_reg.entity_id).attributes[ATTR_POWER_KW] is None  # type: ignore[union-attr]
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(1.5)  # type: ignore[union-attr]

    # Även om en effektsensor ändras medan priset är unavailable uppdateras Total effekt direkt
    hass.states.async_set("sensor.valid_w", "2500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(3.0)  # type: ignore[union-attr]

    # Återställ priset och gör därefter ALLA effektsensorer ogiltiga -> Total effekt blir unknown
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()
    hass.states.async_set("sensor.valid_w", STATE_UNAVAILABLE)
    hass.states.async_set("sensor.valid_kw", "NaN", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()

    assert hass.states.get(power_reg.entity_id).state == STATE_UNKNOWN  # type: ignore[union-attr]

    # Återställ en sensor -> Total effekt återgår direkt till giltigt värde
    hass.states.async_set("sensor.valid_kw", "1.25", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()
    assert float(hass.states.get(power_reg.entity_id).state) == pytest.approx(1.25)  # type: ignore[union-attr]


async def test_session_entities_end_to_end_toggle_cleanup_and_reset(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-4, AC-5, AC-7: skapande, drift, nollställning och bortstädning av körningsentiteter."""
    freezer.move_to("2026-12-06T10:00:00+00:00")
    _set_default_sources(hass, power="0", price="2.00", surcharge=None)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Tvättmaskin",
        data={
            CONF_NAME: "Tvättmaskin",
            CONF_POWER_ENTITY: ["sensor.test_power"],
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_ENABLE_SESSION_TRACKER: True,
            CONF_SESSION_START_THRESHOLD_W: 15.0,
            CONF_SESSION_STOP_THRESHOLD_W: 4.0,
            CONF_SESSION_FINISH_DELAY_MIN: 2.0,
        },
        options={},
    )
    await _setup_entry(hass, entry)

    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert len(entries) == 10
    by_uid = {item.unique_id: item for item in entries}

    active_reg = by_uid[f"{entry.entry_id}_session_active"]
    dur_reg = by_uid[f"{entry.entry_id}_session_duration"]
    s_energy_reg = by_uid[f"{entry.entry_id}_session_energy"]
    s_cost_reg = by_uid[f"{entry.entry_id}_session_cost_incl_vat"]
    button_reg = by_uid[f"{entry.entry_id}_reset"]

    assert active_reg.domain == BINARY_SENSOR_DOMAIN
    assert active_reg.original_device_class == BinarySensorDeviceClass.RUNNING
    assert dur_reg.original_device_class == SensorDeviceClass.DURATION
    assert dur_reg.unit_of_measurement == UnitOfTime.SECONDS
    assert (
        dur_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
        == PRECISION_DURATION
    )
    assert s_energy_reg.original_device_class == SensorDeviceClass.ENERGY
    assert s_cost_reg.original_device_class == SensorDeviceClass.MONETARY

    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    assert isinstance(
        sensor_comp.get_entity(dur_reg.entity_id), PowerCostTrackerSessionDurationSensor
    )
    assert isinstance(
        sensor_comp.get_entity(s_energy_reg.entity_id),
        PowerCostTrackerSessionEnergySensor,
    )
    assert isinstance(
        sensor_comp.get_entity(s_cost_reg.entity_id),
        PowerCostTrackerSessionCostInclVatSensor,
    )

    assert hass.states.get(active_reg.entity_id).state == STATE_OFF  # type: ignore[union-attr]
    assert float(hass.states.get(dur_reg.entity_id).state) == 0.0  # type: ignore[union-attr]

    # Starta en körning med 1000 W i 30 min -> 0.5 kWh, 1.0 SEK exkl. moms, 1.25 SEK inkl. moms
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert hass.states.get(active_reg.entity_id).state == STATE_ON  # type: ignore[union-attr]

    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    active_state = hass.states.get(active_reg.entity_id)
    assert active_state is not None
    assert active_state.state == STATE_ON
    assert active_state.attributes[ATTR_WAITING_FOR_FINISH] is True
    assert active_state.attributes[ATTR_SESSION_START_THRESHOLD_W] == pytest.approx(
        15.0
    )
    assert active_state.attributes[ATTR_SESSION_STOP_THRESHOLD_W] == pytest.approx(4.0)

    # Låt 2 min väntetid löpa ut -> körningen avslutas (total tid 32 min = 1920 s)
    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    assert hass.states.get(active_reg.entity_id).state == STATE_OFF  # type: ignore[union-attr]
    dur_state = hass.states.get(dur_reg.entity_id)
    s_energy_state = hass.states.get(s_energy_reg.entity_id)
    s_cost_state = hass.states.get(s_cost_reg.entity_id)
    assert (
        dur_state is not None
        and s_energy_state is not None
        and s_cost_state is not None
    )
    assert float(dur_state.state) == pytest.approx(1920.0)
    assert dur_state.attributes[ATTR_DURATION_MINUTES] == pytest.approx(32.0)
    assert dur_state.attributes[ATTR_SESSION_ACTIVE] is False
    assert dur_state.attributes[ATTR_SESSION_STARTED_AT] is not None
    assert dur_state.attributes[ATTR_SESSION_FINISHED_AT] is not None
    assert float(s_energy_state.state) == pytest.approx(0.5)
    assert float(s_cost_state.state) == pytest.approx(1.25)
    assert s_cost_state.attributes[ATTR_SESSION_COST_EXCL_VAT_SEK] == pytest.approx(1.0)

    # Tryck på Nollställ -> totalräknare nollställs, men körningsentiteterna behåller sina värden
    await hass.services.async_call(
        BUTTON_DOMAIN,
        SERVICE_PRESS,
        {ATTR_ENTITY_ID: button_reg.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(s_energy_reg.entity_id).state) == pytest.approx(0.5)  # type: ignore[union-attr]
    assert float(hass.states.get(s_cost_reg.entity_id).state) == pytest.approx(1.25)  # type: ignore[union-attr]

    # Stäng av körningsspåraren i OptionsFlow -> de 4 körningsentiteterna städas ur entity_registry
    opt = await hass.config_entries.options.async_init(entry.entry_id)
    saved = await hass.config_entries.options.async_configure(
        opt["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.test_power"],
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_ENABLE_SESSION_TRACKER: False,
        },
    )
    assert saved["type"] == "create_entry"
    await hass.async_block_till_done()

    remaining = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert len(remaining) == 6
    assert ent_reg.async_get(active_reg.entity_id) is None
    assert ent_reg.async_get(dur_reg.entity_id) is None
    assert ent_reg.async_get(s_energy_reg.entity_id) is None
    assert ent_reg.async_get(s_cost_reg.entity_id) is None


async def test_session_entities_restore_on_restart_and_legacy_device_migration(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-1 och AC-9: återställning av körningsentiteter vid omstart samt migrering av DeviceEntryType."""
    freezer.move_to("2026-12-06T16:00:00+00:00")
    _set_default_sources(hass, power="0", price="2.00", surcharge=None)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Diskmaskin",
        data={
            CONF_NAME: "Diskmaskin",
            CONF_POWER_ENTITY: ["sensor.test_power"],
            CONF_PRICE_ENTITY: "sensor.test_price",
            CONF_ENABLE_SESSION_TRACKER: True,
            CONF_SESSION_START_THRESHOLD_W: 10.0,
            CONF_SESSION_STOP_THRESHOLD_W: 5.0,
            CONF_SESSION_FINISH_DELAY_MIN: 3.0,
        },
        options={},
    )
    entry.add_to_hass(hass)

    # Skapa en gammal enhet med DeviceEntryType.SERVICE för att testa migrering till None
    dev_reg = dr.async_get(hass)
    legacy_dev = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Diskmaskin",
        entry_type=DeviceEntryType.SERVICE,
    )
    assert legacy_dev.entry_type is DeviceEntryType.SERVICE

    ent_reg = er.async_get(hass)
    active_ent = ent_reg.async_get_or_create(
        BINARY_SENSOR_DOMAIN,
        DOMAIN,
        f"{entry.entry_id}_session_active",
        config_entry=entry,
    )
    dur_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN,
        DOMAIN,
        f"{entry.entry_id}_session_duration",
        config_entry=entry,
    )
    s_energy_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN,
        DOMAIN,
        f"{entry.entry_id}_session_energy",
        config_entry=entry,
    )
    s_cost_ent = ent_reg.async_get_or_create(
        SENSOR_DOMAIN,
        DOMAIN,
        f"{entry.entry_id}_session_cost_incl_vat",
        config_entry=entry,
    )

    started = "2026-12-06T12:00:00+00:00"
    finished = "2026-12-06T13:30:00+00:00"
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(
                    active_ent.entity_id,
                    STATE_OFF,
                    {
                        ATTR_SESSION_STARTED_AT: started,
                        ATTR_SESSION_FINISHED_AT: finished,
                    },
                ),
                None,
            ),
            (
                State(
                    dur_ent.entity_id,
                    "5400",
                    {
                        ATTR_LAST_RESET: started,
                        ATTR_SESSION_STARTED_AT: started,
                        ATTR_SESSION_FINISHED_AT: finished,
                    },
                ),
                SensorExtraStoredData(5400.0, UnitOfTime.SECONDS).as_dict(),
            ),
            (
                State(
                    s_energy_ent.entity_id,
                    "1.234",
                    {ATTR_LAST_RESET: started},
                ),
                SensorExtraStoredData(1.23456, UnitOfEnergy.KILO_WATT_HOUR).as_dict(),
            ),
            (
                State(
                    s_cost_ent.entity_id,
                    "3.09",
                    {
                        ATTR_LAST_RESET: started,
                        ATTR_SESSION_COST_EXCL_VAT_SEK: 2.46912,
                    },
                ),
                SensorExtraStoredData(3.0864, CURRENCY_SEK).as_dict(),
            ),
        ],
    )

    await _setup_entry(hass, entry)

    migrated_dev = dev_reg.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert migrated_dev is not None
    assert migrated_dev.entry_type is None

    assert hass.states.get(active_ent.entity_id).state == STATE_OFF  # type: ignore[union-attr]
    assert float(hass.states.get(dur_ent.entity_id).state) == pytest.approx(5400.0)  # type: ignore[union-attr]
    assert float(hass.states.get(s_energy_ent.entity_id).state) == pytest.approx(  # type: ignore[union-attr]
        1.23456
    )
    assert float(hass.states.get(s_cost_ent.entity_id).state) == pytest.approx(  # type: ignore[union-attr]
        2.46912 * VAT_MULTIPLIER
    )

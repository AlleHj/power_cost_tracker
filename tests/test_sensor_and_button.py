# Version: 2026-12-05 - End-to-end- och plattformstester för sensorer och knapp (Task 4 / AC-3, AC-4, AC-6, AC-9, AC-10, AC-13, AC-14)
"""Tests for Power Cost Tracker sensor and button platforms."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from freezegun.api import FrozenDateTimeFactory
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
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed_exact,
    mock_restore_cache,
    mock_restore_cache_with_extra_data,
)

from custom_components.power_cost_tracker.const import (
    ATTR_COST_RATE_SEK_PER_HOUR,
    ATTR_LAST_RESET,
    ATTR_POWER_KW,
    ATTR_TOTAL_PRICE_SEK_PER_KWH,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SURCHARGE_ENTITY,
    CURRENCY_SEK,
    DOMAIN,
    MANUFACTURER,
    MODEL,
    PRECISION_COST,
    PRECISION_ENERGY,
)
from custom_components.power_cost_tracker.sensor import (
    PowerCostTrackerCostSensor,
    PowerCostTrackerEnergySensor,
    _parse_restored_float,
    _parse_restored_last_reset,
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
) -> tuple[er.RegistryEntry, er.RegistryEntry, er.RegistryEntry]:
    """Return (cost_entry, energy_entry, button_entry) for a config entry."""
    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    by_unique_id = {item.unique_id: item for item in entries}
    return (
        by_unique_id[f"{entry.entry_id}_cost"],
        by_unique_id[f"{entry.entry_id}_energy"],
        by_unique_id[f"{entry.entry_id}_reset"],
    )


async def test_device_and_entities_metadata_matches_spec(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify AC-4 DeviceInfo and exact 3 entities with metadata and precision."""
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
    assert device.entry_type is DeviceEntryType.SERVICE

    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    assert len(entries) == 3

    cost_reg, energy_reg, button_reg = _get_entry_entities(hass, entry)
    assert cost_reg.domain == SENSOR_DOMAIN
    assert cost_reg.device_id == device.id
    assert cost_reg.translation_key == "cost"
    assert cost_reg.original_device_class == SensorDeviceClass.MONETARY
    assert cost_reg.unit_of_measurement == CURRENCY_SEK
    assert (
        cost_reg.options.get(SENSOR_DOMAIN, {}).get("suggested_display_precision")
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

    assert button_reg.domain == BUTTON_DOMAIN
    assert button_reg.device_id == device.id
    assert button_reg.translation_key == "reset"
    assert button_reg.original_device_class is None

    cost_state = hass.states.get(cost_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    button_state = hass.states.get(button_reg.entity_id)
    assert cost_state is not None
    assert energy_state is not None
    assert button_state is not None

    assert cost_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert energy_state.attributes["state_class"] == SensorStateClass.TOTAL
    assert cost_state.attributes["friendly_name"] == "Torktumlare Cost"
    assert energy_state.attributes["friendly_name"] == "Torktumlare Energy"
    assert button_state.attributes["friendly_name"] == "Torktumlare Reset"

    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    button_comp = hass.data["entity_components"][BUTTON_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    reset_entity = button_comp.get_entity(button_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)
    assert cost_entity.has_entity_name is True
    assert energy_entity.has_entity_name is True
    assert reset_entity.has_entity_name is True


async def test_sensor_precision_attributes_and_unavailable_sources(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-9 full float precision, attributes, last_reset, and outage behavior."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="1234", price="1.234567", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    await _setup_entry(hass, entry)

    cost_reg, energy_reg, _ = _get_entry_entities(hass, entry)
    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)

    # +137 s at 1.234 kW, 1.234567 SEK/kWh -> non-rounded float precision
    freezer.tick(timedelta(seconds=137))
    hass.states.async_set("sensor.test_power", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_energy = 1.234 * (137.0 / 3600.0)
    expected_cost = expected_energy * 1.234567

    cost_state = hass.states.get(cost_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    assert cost_state is not None and energy_state is not None

    assert cost_entity.native_value == expected_cost
    assert energy_entity.native_value == expected_energy
    assert float(cost_state.state) == pytest.approx(expected_cost, rel=1e-12)
    assert float(energy_state.state) == pytest.approx(expected_energy, rel=1e-12)

    expected_reset = datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)
    assert cost_entity.last_reset == expected_reset
    assert energy_entity.last_reset == expected_reset
    assert cost_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert energy_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert cost_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] == pytest.approx(
        1.234567
    )
    assert cost_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] == pytest.approx(
        0.5 * 1.234567
    )
    assert energy_state.attributes[ATTR_POWER_KW] == pytest.approx(0.5)

    # When power source becomes unavailable, attributes become None while totals persist
    freezer.tick(timedelta(seconds=30))
    hass.states.async_set("sensor.test_power", STATE_UNAVAILABLE)
    await hass.async_block_till_done()

    expected_energy += 0.5 * (30.0 / 3600.0)
    expected_cost += (0.5 * (30.0 / 3600.0)) * 1.234567

    cost_state = hass.states.get(cost_reg.entity_id)
    energy_state = hass.states.get(energy_reg.entity_id)
    assert cost_state is not None and energy_state is not None
    assert float(cost_state.state) == pytest.approx(expected_cost)
    assert float(energy_state.state) == pytest.approx(expected_energy)
    assert cost_state.attributes[ATTR_TOTAL_PRICE_SEK_PER_KWH] is None
    assert cost_state.attributes[ATTR_COST_RATE_SEK_PER_HOUR] is None
    assert energy_state.attributes[ATTR_POWER_KW] is None


async def test_reset_button_press_finalizes_interval_and_resets_both_sensors(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-10 button.press finalizes partial interval, resets to 0.0, and updates last_reset."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_default_sources(hass, power="2000", price="1.50", surcharge="0.50")
    entry = _create_entry()
    await _setup_entry(hass, entry)

    cost_reg, energy_reg, button_reg = _get_entry_entities(hass, entry)
    sensor_comp = hass.data["entity_components"][SENSOR_DOMAIN]
    cost_entity = sensor_comp.get_entity(cost_reg.entity_id)
    energy_entity = sensor_comp.get_entity(energy_reg.entity_id)
    assert isinstance(cost_entity, PowerCostTrackerCostSensor)
    assert isinstance(energy_entity, PowerCostTrackerEnergySensor)

    # Accumulate for 30 minutes -> 1.0 kWh, 2.0 SEK
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(2.0)  # type: ignore[union-attr]

    # Advance 15 minutes more at 1.0 kW before pressing reset button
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
    energy_state = hass.states.get(energy_reg.entity_id)
    assert cost_state is not None and energy_state is not None
    assert float(cost_state.state) == 0.0
    assert float(energy_state.state) == 0.0
    assert cost_entity.last_reset == expected_reset
    assert energy_entity.last_reset == expected_reset
    assert cost_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert energy_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()

    # Post-reset consumption counts only from reset time
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_reg.entity_id).state) == pytest.approx(0.5)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_reg.entity_id).state) == pytest.approx(1.0)  # type: ignore[union-attr]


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

    cost_reg, energy_reg, _ = _get_entry_entities(hass, entry)

    # Accumulate 30 minutes at 2.0 kW, 2.00 SEK/kWh -> 1.0 kWh, 2.0 SEK
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "2000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    # Force a state write so exact totals are in state machine prior to reload
    freezer.tick(timedelta(minutes=15))
    hass.states.async_set("sensor.test_power", "1500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    pre_cost = float(hass.states.get(cost_reg.entity_id).state)  # type: ignore[union-attr]
    pre_energy = float(hass.states.get(energy_reg.entity_id).state)  # type: ignore[union-attr]
    pre_reset = hass.states.get(cost_reg.entity_id).attributes[ATTR_LAST_RESET]  # type: ignore[union-attr]
    assert pre_energy == pytest.approx(1.5)
    assert pre_cost == pytest.approx(3.0)

    # Update options (switch entities and clear surcharge_entity)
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
    post_energy_state = hass.states.get(energy_reg.entity_id)
    assert post_cost_state is not None and post_energy_state is not None
    assert float(post_cost_state.state) == pytest.approx(pre_cost)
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

    cost_reg, energy_reg, _ = _get_entry_entities(hass, entry)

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

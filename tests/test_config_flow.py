# Version: 2026-12-05 - Tester för ConfigFlow och OptionsFlow (Task 2, 7, 8 / AC-2, AC-3, AC-16, AC-17)
"""Tests for Power Cost Tracker config flow and options flow."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from homeassistant import config_entries
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import selector

from custom_components.power_cost_tracker.const import (
    CONF_INITIAL_COST_SEK,
    CONF_INITIAL_ENERGY_KWH,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SURCHARGE_ENTITY,
    DOMAIN,
    ERROR_ENTITY_NOT_FOUND,
    ERROR_INVALID_ENTITY_DOMAIN,
    ERROR_INVALID_INITIAL_VALUE,
    ERROR_INVALID_NAME,
)
from tests.ha_compat import MockConfigEntry

COMPONENT_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "power_cost_tracker"
)


def _register_default_entities(hass: HomeAssistant) -> None:
    """Register valid source entities in hass.states."""
    hass.states.async_set("sensor.dryer_power", "1500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.washer_power", "800", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "input_number.manual_power", "1.2", {"unit_of_measurement": "kW"}
    )
    hass.states.async_set(
        "sensor.nordpool_price", "1.45", {"unit_of_measurement": "SEK/kWh"}
    )
    hass.states.async_set(
        "input_number.fixed_price", "1.20", {"unit_of_measurement": "SEK/kWh"}
    )
    hass.states.async_set(
        "sensor.grid_surcharge", "0.45", {"unit_of_measurement": "SEK/kWh"}
    )
    hass.states.async_set(
        "input_number.extra_surcharge", "0.15", {"unit_of_measurement": "SEK/kWh"}
    )


def test_all_component_python_files_have_version_header() -> None:
    """Verify every Python file in the integration starts with # Version: YYYY-MM-DD."""
    py_files = sorted(COMPONENT_DIR.glob("*.py"))
    assert py_files
    for py_file in py_files:
        first_line = py_file.read_text(encoding="utf-8").splitlines()[0]
        assert re.match(r"^# Version: \d{4}-\d{2}-\d{2} - .+", first_line), (
            f"Missing # Version header in {py_file.name}"
        )


async def test_config_flow_shows_initial_form_and_serializes_schema(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify initial user form is shown with expected fields and selectors."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}

    schema_fields = {
        str(marker.schema): validator
        for marker, validator in result["data_schema"].schema.items()
    }
    assert list(schema_fields.keys()) == [
        CONF_NAME,
        CONF_POWER_ENTITY,
        CONF_PRICE_ENTITY,
        CONF_SURCHARGE_ENTITY,
    ]
    assert isinstance(schema_fields[CONF_NAME], selector.TextSelector)

    power_sel = schema_fields[CONF_POWER_ENTITY]
    assert isinstance(power_sel, selector.EntitySelector)
    power_serialized = power_sel.serialize()["selector"]["entity"]
    assert power_serialized["domain"] == ["sensor"]
    assert power_serialized["device_class"] == [SensorDeviceClass.POWER]
    assert power_serialized["multiple"] is True

    for entity_field in (CONF_PRICE_ENTITY, CONF_SURCHARGE_ENTITY):
        entity_sel = schema_fields[entity_field]
        assert isinstance(entity_sel, selector.EntitySelector)
        assert entity_sel.serialize()["selector"]["entity"]["domain"] == [
            "sensor",
            "input_number",
        ]


async def test_config_flow_success_without_surcharge_and_trimmed_name(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify creating a config entry without optional surcharge trims the name."""
    _register_default_entities(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "  Torktumlare  ",
            CONF_POWER_ENTITY: ["sensor.dryer_power"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "Torktumlare"
    assert result2["data"] == {
        CONF_NAME: "Torktumlare",
        CONF_POWER_ENTITY: ["sensor.dryer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
    }
    assert CONF_SURCHARGE_ENTITY not in result2["data"]


@pytest.mark.parametrize("empty_surcharge", ["", "   ", None])
async def test_config_flow_success_with_empty_surcharge_omits_key(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    empty_surcharge: str | None,
) -> None:
    """Verify empty or None surcharge_entity is omitted from saved entry data."""
    _register_default_entities(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    user_input: dict[str, Any] = {
        CONF_NAME: "Tvättmaskin",
        CONF_POWER_ENTITY: "sensor.washer_power",
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_SURCHARGE_ENTITY: empty_surcharge,
    }
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=user_input
    )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_SURCHARGE_ENTITY not in result2["data"]


async def test_config_flow_success_with_input_numbers_and_multiple_instances(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify input_number entities work and multiple instances can be created."""
    _register_default_entities(hass)

    first = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    first_done = await hass.config_entries.flow.async_configure(
        first["flow_id"],
        user_input={
            CONF_NAME: "Billaddare",
            CONF_POWER_ENTITY: ["sensor.dryer_power"],
            CONF_PRICE_ENTITY: "input_number.fixed_price",
            CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
        },
    )
    assert first_done["type"] is FlowResultType.CREATE_ENTRY
    assert first_done["data"] == {
        CONF_NAME: "Billaddare",
        CONF_POWER_ENTITY: ["sensor.dryer_power"],
        CONF_PRICE_ENTITY: "input_number.fixed_price",
        CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
    }

    second = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    second_done = await hass.config_entries.flow.async_configure(
        second["flow_id"],
        user_input={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
        },
    )
    assert second_done["type"] is FlowResultType.CREATE_ENTRY
    assert len(hass.config_entries.async_entries(DOMAIN)) == 2


@pytest.mark.parametrize("initial_state", [STATE_UNAVAILABLE, STATE_UNKNOWN])
async def test_config_flow_accepts_unavailable_or_unknown_existing_entities(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    initial_state: str,
) -> None:
    """Verify existing entities with unavailable/unknown states are accepted."""
    hass.states.async_set("sensor.temp_power", initial_state)
    hass.states.async_set("sensor.temp_price", initial_state)
    hass.states.async_set("sensor.temp_surcharge", initial_state)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: "Värmepump",
            CONF_POWER_ENTITY: "sensor.temp_power",
            CONF_PRICE_ENTITY: "sensor.temp_price",
            CONF_SURCHARGE_ENTITY: "sensor.temp_surcharge",
        },
    )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "Värmepump"


@pytest.mark.parametrize("invalid_name", ["", "   "])
async def test_config_flow_invalid_name_error(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    invalid_name: str,
) -> None:
    """Verify empty or whitespace-only name produces invalid_name error."""
    _register_default_entities(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_NAME: invalid_name,
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {CONF_NAME: ERROR_INVALID_NAME}


@pytest.mark.parametrize(
    "missing_field",
    [CONF_POWER_ENTITY, CONF_PRICE_ENTITY, CONF_SURCHARGE_ENTITY],
)
async def test_config_flow_entity_not_found_error(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    missing_field: str,
) -> None:
    """Verify missing entities report entity_not_found on the respective field."""
    _register_default_entities(hass)

    user_input: dict[str, Any] = {
        CONF_NAME: "Test",
        CONF_POWER_ENTITY: ["sensor.dryer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
    }
    if missing_field == CONF_POWER_ENTITY:
        user_input[missing_field] = ["sensor.dryer_power", "sensor.does_not_exist"]
    else:
        user_input[missing_field] = "sensor.does_not_exist"

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=user_input
    )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {missing_field: ERROR_ENTITY_NOT_FOUND}


@pytest.mark.parametrize(
    ("bad_field", "bad_entity"),
    [
        (CONF_POWER_ENTITY, "light.lamp"),
        (CONF_POWER_ENTITY, ["sensor.dryer_power", "input_number.manual_power"]),
        (CONF_PRICE_ENTITY, "switch.plug"),
        (CONF_SURCHARGE_ENTITY, "binary_sensor.door"),
    ],
)
async def test_config_flow_invalid_entity_domain_error(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    bad_field: str,
    bad_entity: str | list[str],
) -> None:
    """Verify unsupported entity domains report invalid_entity_domain."""
    _register_default_entities(hass)
    if isinstance(bad_entity, str):
        hass.states.async_set(bad_entity, "on")

    user_input: dict[str, Any] = {
        CONF_NAME: "Test",
        CONF_POWER_ENTITY: ["sensor.dryer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
    }
    user_input[bad_field] = bad_entity

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input=user_input
    )

    assert result2["type"] is FlowResultType.FORM
    assert result2["errors"] == {bad_field: ERROR_INVALID_ENTITY_DOMAIN}


def _extract_suggested_values(schema: Any) -> dict[str, Any]:
    """Extract suggested_value mappings from a voluptuous schema."""
    suggested: dict[str, Any] = {}
    for marker in schema.schema:
        if marker.description and "suggested_value" in marker.description:
            suggested[str(marker.schema)] = marker.description["suggested_value"]
    return suggested


async def test_options_flow_prefills_from_data_and_updates_entities(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify OptionsFlow pre-fills from entry.data and saves updated options."""
    _register_default_entities(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
        },
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    assert _extract_suggested_values(result["data_schema"]) == {
        CONF_POWER_ENTITY: ["sensor.dryer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }

    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.dryer_power", "sensor.washer_power"],
            CONF_PRICE_ENTITY: "input_number.fixed_price",
            CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
        },
    )

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["data"] == {
        CONF_POWER_ENTITY: ["sensor.dryer_power", "sensor.washer_power"],
        CONF_PRICE_ENTITY: "input_number.fixed_price",
        CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }


async def test_options_flow_clear_surcharge_does_not_fallback_to_data(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar att rensad surcharge_entity sparas och inte faller tillbaka till data."""
    _register_default_entities(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_SURCHARGE_ENTITY: "sensor.grid_surcharge",
        },
        options={},
    )
    entry.add_to_hass(hass)

    # First options flow: clear surcharge_entity
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.washer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_SURCHARGE_ENTITY: "",
        },
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_POWER_ENTITY: ["sensor.washer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }
    assert CONF_SURCHARGE_ENTITY not in entry.options

    # Second options flow: surcharge_entity must remain cleared (no fallback to entry.data)
    reopened = await hass.config_entries.options.async_init(entry.entry_id)
    assert reopened["type"] is FlowResultType.FORM
    suggested = _extract_suggested_values(reopened["data_schema"])
    assert suggested == {
        CONF_POWER_ENTITY: ["sensor.washer_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }
    assert CONF_SURCHARGE_ENTITY not in suggested


async def test_options_flow_validation_errors_and_suggested_preservation(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify OptionsFlow validates missing entities and invalid domains."""
    _register_default_entities(hass)
    hass.states.async_set("light.living_room", "on")

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)

    # entity_not_found
    missing = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.missing"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert missing["type"] is FlowResultType.FORM
    assert missing["errors"] == {CONF_POWER_ENTITY: ERROR_ENTITY_NOT_FOUND}
    assert _extract_suggested_values(missing["data_schema"]) == {
        CONF_POWER_ENTITY: ["sensor.missing"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }

    # invalid_entity_domain
    wrong_domain = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "light.living_room",
            CONF_SURCHARGE_ENTITY: "sensor.does_not_exist",
        },
    )
    assert wrong_domain["type"] is FlowResultType.FORM
    assert wrong_domain["errors"] == {
        CONF_PRICE_ENTITY: ERROR_INVALID_ENTITY_DOMAIN,
        CONF_SURCHARGE_ENTITY: ERROR_ENTITY_NOT_FOUND,
    }


async def test_options_flow_accepts_unavailable_entities(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify OptionsFlow accepts existing entities in unavailable/unknown state."""
    hass.states.async_set("sensor.dryer_power", STATE_UNAVAILABLE)
    hass.states.async_set("sensor.nordpool_price", STATE_UNKNOWN)
    hass.states.async_set("sensor.new_power", STATE_UNAVAILABLE)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    updated = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.new_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert updated["type"] is FlowResultType.CREATE_ENTRY
    assert updated["data"] == {
        CONF_POWER_ENTITY: ["sensor.new_power"],
        CONF_PRICE_ENTITY: "sensor.nordpool_price",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }


async def test_options_flow_prefills_surcharge_from_existing_options(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar att OptionsFlow föredrar entry.options framför entry.data."""
    _register_default_entities(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Torktumlare",
        data={
            CONF_NAME: "Torktumlare",
            CONF_POWER_ENTITY: ["sensor.dryer_power"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
        options={
            CONF_POWER_ENTITY: ["sensor.washer_power", "sensor.dryer_power"],
            CONF_PRICE_ENTITY: "input_number.fixed_price",
            CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
        },
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert _extract_suggested_values(result["data_schema"]) == {
        CONF_POWER_ENTITY: ["sensor.washer_power", "sensor.dryer_power"],
        CONF_PRICE_ENTITY: "input_number.fixed_price",
        CONF_SURCHARGE_ENTITY: "input_number.extra_surcharge",
        CONF_INITIAL_ENERGY_KWH: 0.0,
        CONF_INITIAL_COST_SEK: 0.0,
    }


async def test_options_flow_initial_values_schema_validation_and_parsing(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar AC-16: NumberSelector, validering och parsning av startvärden i OptionsFlow."""
    _register_default_entities(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Uteförbrukning",
        data={
            CONF_NAME: "Uteförbrukning",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
        options={},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema_fields = {
        str(marker.schema): validator
        for marker, validator in result["data_schema"].schema.items()
    }
    assert isinstance(schema_fields[CONF_INITIAL_ENERGY_KWH], selector.NumberSelector)
    assert isinstance(schema_fields[CONF_INITIAL_COST_SEK], selector.NumberSelector)
    assert (
        schema_fields[CONF_INITIAL_ENERGY_KWH].serialize()["selector"]["number"][
            "unit_of_measurement"
        ]
        == "kWh"
    )
    assert (
        schema_fields[CONF_INITIAL_COST_SEK].serialize()["selector"]["number"][
            "unit_of_measurement"
        ]
        == "SEK"
    )

    # Negativa och icke-numeriska värden ger invalid_initial_value
    invalid = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_INITIAL_ENERGY_KWH: -5.0,
            CONF_INITIAL_COST_SEK: "ej_siffra",
        },
    )
    assert invalid["type"] is FlowResultType.FORM
    assert invalid["errors"] == {
        CONF_INITIAL_ENERGY_KWH: ERROR_INVALID_INITIAL_VALUE,
        CONF_INITIAL_COST_SEK: ERROR_INVALID_INITIAL_VALUE,
    }

    # Giltiga decimaltal (inklusive kommatecken eller sträng) sparas som float
    valid = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
            CONF_INITIAL_ENERGY_KWH: "125,5",
            CONF_INITIAL_COST_SEK: 240.75,
        },
    )
    assert valid["type"] is FlowResultType.CREATE_ENTRY
    assert valid["data"][CONF_INITIAL_ENERGY_KWH] == pytest.approx(125.5)
    assert valid["data"][CONF_INITIAL_COST_SEK] == pytest.approx(240.75)


async def test_config_flow_rejects_malformed_entity_id_via_selector(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verify malformed entity IDs without a domain fall back to EntitySelector validation."""
    _register_default_entities(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            user_input={
                CONF_NAME: "Test",
                CONF_POWER_ENTITY: "not_an_entity_id",
                CONF_PRICE_ENTITY: "sensor.nordpool_price",
            },
        )


async def test_config_flow_power_entities_empty_multiple_and_legacy_string(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar AC-17: tom lista, flera W/kW-sensorer samt normalisering av sträng."""
    _register_default_entities(hass)
    hass.states.async_set("sensor.ev_power_kw", "3.6", {"unit_of_measurement": "kW"})

    # 1) Tom lista (0 effektsensorer) accepteras utan fel
    res_empty = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    done_empty = await hass.config_entries.flow.async_configure(
        res_empty["flow_id"],
        user_input={
            CONF_NAME: "Tom mätare",
            CONF_POWER_ENTITY: [],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert done_empty["type"] is FlowResultType.CREATE_ENTRY
    assert done_empty["data"][CONF_POWER_ENTITY] == []

    # 2) Flera sensorer med blandade enheter (W + kW) sparas i en lista
    res_multi = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    done_multi = await hass.config_entries.flow.async_configure(
        res_multi["flow_id"],
        user_input={
            CONF_NAME: "Grupp W och kW",
            CONF_POWER_ENTITY: ["sensor.dryer_power", "sensor.ev_power_kw"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert done_multi["type"] is FlowResultType.CREATE_ENTRY
    assert done_multi["data"][CONF_POWER_ENTITY] == [
        "sensor.dryer_power",
        "sensor.ev_power_kw",
    ]

    # 3) Äldre enskild sträng normaliseras automatiskt till lista
    res_str = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    done_str = await hass.config_entries.flow.async_configure(
        res_str["flow_id"],
        user_input={
            CONF_NAME: "Enskild sträng",
            CONF_POWER_ENTITY: "sensor.dryer_power",
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert done_str["type"] is FlowResultType.CREATE_ENTRY
    assert done_str["data"][CONF_POWER_ENTITY] == ["sensor.dryer_power"]


async def test_options_flow_add_remove_and_clear_power_entities(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar AC-17: lägga till, ta bort och rensa effektsensorer helt i OptionsFlow."""
    _register_default_entities(hass)
    hass.states.async_set("sensor.ev_power_kw", "2.2", {"unit_of_measurement": "kW"})

    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Huvudmätare",
        data={
            CONF_NAME: "Huvudmätare",
            CONF_POWER_ENTITY: ["sensor.dryer_power"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
        options={},
    )
    entry.add_to_hass(hass)

    # Steg 1: Lägg till ytterligare två effektsensorer
    init1 = await hass.config_entries.options.async_init(entry.entry_id)
    assert _extract_suggested_values(init1["data_schema"])[CONF_POWER_ENTITY] == [
        "sensor.dryer_power"
    ]
    save1 = await hass.config_entries.options.async_configure(
        init1["flow_id"],
        user_input={
            CONF_POWER_ENTITY: [
                "sensor.dryer_power",
                "sensor.washer_power",
                "sensor.ev_power_kw",
            ],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert save1["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_POWER_ENTITY] == [
        "sensor.dryer_power",
        "sensor.washer_power",
        "sensor.ev_power_kw",
    ]

    # Steg 2: Ta bort en sensor ur listan
    init2 = await hass.config_entries.options.async_init(entry.entry_id)
    assert _extract_suggested_values(init2["data_schema"])[CONF_POWER_ENTITY] == [
        "sensor.dryer_power",
        "sensor.washer_power",
        "sensor.ev_power_kw",
    ]
    save2 = await hass.config_entries.options.async_configure(
        init2["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.dryer_power", "sensor.ev_power_kw"],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert save2["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_POWER_ENTITY] == [
        "sensor.dryer_power",
        "sensor.ev_power_kw",
    ]

    # Steg 3: Rensa listan helt -> [] sparas och faller INTE tillbaka till entry.data
    init3 = await hass.config_entries.options.async_init(entry.entry_id)
    save3 = await hass.config_entries.options.async_configure(
        init3["flow_id"],
        user_input={
            CONF_POWER_ENTITY: [],
            CONF_PRICE_ENTITY: "sensor.nordpool_price",
        },
    )
    assert save3["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_POWER_ENTITY] == []

    reopened = await hass.config_entries.options.async_init(entry.entry_id)
    assert _extract_suggested_values(reopened["data_schema"])[CONF_POWER_ENTITY] == []

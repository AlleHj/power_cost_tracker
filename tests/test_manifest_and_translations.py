# Version: 2026-12-06 - Tester för metadata, konstanter och översättningar (Task 1 / AC-1)
"""Tester för manifest, konstanter, strängar och språkfiler."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from homeassistant import loader
from homeassistant.const import CONF_NAME as HA_CONF_NAME
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from custom_components.power_cost_tracker import const

COMPONENT_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "power_cost_tracker"
)
MANIFEST_PATH = COMPONENT_DIR / "manifest.json"
STRINGS_PATH = COMPONENT_DIR / "strings.json"
TRANSLATIONS_DIR = COMPONENT_DIR / "translations"
SV_TRANSLATIONS_PATH = TRANSLATIONS_DIR / "sv.json"
EN_TRANSLATIONS_PATH = TRANSLATIONS_DIR / "en.json"


def _load_json(path: Path) -> dict[str, Any]:
    """Läser och parsar en JSON-fil som en ordbok."""
    assert path.is_file(), f"Missing expected JSON file: {path}"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"Expected JSON object in {path}"
    return data


def _collect_leaf_paths(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Samlar punktseparerade sökvägar för alla lövvärden i en nästlad ordbok."""
    leaves: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            leaves.update(_collect_leaf_paths(value, path))
        else:
            leaves[path] = value
    return leaves


def test_manifest_valid_and_matches_spec() -> None:
    """Verifierar att manifest.json har integration_type 'device' och följer AC-1."""
    manifest = _load_json(MANIFEST_PATH)

    assert manifest["domain"] == "power_cost_tracker"
    assert manifest["name"] == "Power Cost Tracker"
    assert manifest["config_flow"] is True
    assert manifest["integration_type"] == "device"
    assert manifest["iot_class"] == "calculated"
    assert "categories" not in manifest
    assert manifest["dependencies"] == []
    assert manifest["requirements"] == []
    assert isinstance(manifest["version"], str) and manifest["version"].strip()
    assert isinstance(manifest["codeowners"], list) and len(manifest["codeowners"]) > 0
    assert "custom_components.power_cost_tracker" in manifest["loggers"]


async def test_homeassistant_loads_integration_manifest(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar att Home Assistants loader läser in manifestet med typen 'device'."""
    integration = await loader.async_get_integration(hass, const.DOMAIN)

    assert integration.domain == "power_cost_tracker"
    assert integration.integration_type == "device"
    assert integration.iot_class == "calculated"
    assert integration.config_flow is True


def test_const_python_version_header() -> None:
    """Verifierar att const.py inleds med en giltig # Version: YYYY-MM-DD-rad."""
    first_line = (
        (COMPONENT_DIR / "const.py").read_text(encoding="utf-8").splitlines()[0]
    )
    assert re.match(r"^# Version: \d{4}-\d{2}-\d{2} - .+", first_line)


def test_constants_match_spec() -> None:
    """Verifierar att samtliga konstanter i const.py matchar docs/SPEC.md."""
    assert const.DOMAIN == "power_cost_tracker"
    assert const.PLATFORMS == [
        Platform.SENSOR,
        Platform.BINARY_SENSOR,
        Platform.BUTTON,
    ]

    assert const.CONF_NAME == HA_CONF_NAME == "name"
    assert const.CONF_POWER_ENTITY == "power_entity"
    assert const.CONF_PRICE_ENTITY == "price_entity"
    assert const.CONF_SURCHARGE_ENTITY == "surcharge_entity"
    assert const.CONF_INITIAL_ENERGY_KWH == "initial_energy_kwh"
    assert const.CONF_INITIAL_COST_SEK == "initial_cost_sek"
    assert const.CONF_ENABLE_SESSION_TRACKER == "enable_session_tracker"
    assert const.CONF_SESSION_START_THRESHOLD_W == "session_start_threshold_w"
    assert const.CONF_SESSION_STOP_THRESHOLD_W == "session_stop_threshold_w"
    assert const.CONF_SESSION_FINISH_DELAY_MIN == "session_finish_delay_minutes"

    assert const.ALLOWED_ENTITY_DOMAINS == ["sensor", "input_number"]
    assert const.HEARTBEAT_INTERVAL_SECONDS == 60
    assert const.VAT_MULTIPLIER == 1.25
    assert const.SERVICE_RESET == "reset"
    assert const.EVENT_SESSION_STARTED == "power_cost_tracker_session_started"
    assert const.EVENT_SESSION_FINISHED == "power_cost_tracker_session_finished"

    assert const.MANUFACTURER == "Power Cost Tracker"
    assert const.MODEL == "Virtual Energy & Cost Meter"
    assert const.CURRENCY_SEK == "SEK"
    assert const.UNIT_SEK_PER_HOUR == "SEK/h"
    assert const.DEFAULT_SURCHARGE_SEK_PER_KWH == 0.0
    assert const.DEFAULT_INITIAL_ENERGY_KWH == 0.0
    assert const.DEFAULT_INITIAL_COST_SEK == 0.0
    assert const.DEFAULT_ENABLE_SESSION_TRACKER is False
    assert const.DEFAULT_SESSION_START_THRESHOLD_W == 10.0
    assert const.DEFAULT_SESSION_STOP_THRESHOLD_W == 5.0
    assert const.DEFAULT_SESSION_FINISH_DELAY_MIN == 3.0
    assert const.PRECISION_COST == 2
    assert const.PRECISION_ENERGY == 3
    assert const.PRECISION_POWER == 3
    assert const.PRECISION_DURATION == 0

    assert const.ATTR_COST_RATE_SEK_PER_HOUR == "cost_rate_sek_per_hour"
    assert const.ATTR_DURATION_MINUTES == "duration_minutes"
    assert const.ATTR_LAST_RESET == "last_reset"
    assert const.ATTR_POWER_KW == "power_kw"
    assert const.ATTR_SESSION_ACTIVE == "session_active"
    assert const.ATTR_SESSION_COST_EXCL_VAT_SEK == "session_cost_excl_vat_sek"
    assert const.ATTR_SESSION_FINISH_DELAY_MIN == "session_finish_delay_minutes"
    assert const.ATTR_SESSION_FINISHED_AT == "session_finished_at"
    assert const.ATTR_SESSION_START_THRESHOLD_W == "session_start_threshold_w"
    assert const.ATTR_SESSION_STARTED_AT == "session_started_at"
    assert const.ATTR_SESSION_STOP_THRESHOLD_W == "session_stop_threshold_w"
    assert (
        const.ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH
        == "total_price_incl_vat_sek_per_kwh"
    )
    assert const.ATTR_TOTAL_PRICE_SEK_PER_KWH == "total_price_sek_per_kwh"
    assert const.ATTR_WAITING_FOR_FINISH == "waiting_for_finish"

    assert const.ERROR_INVALID_NAME == "invalid_name"
    assert const.ERROR_ENTITY_NOT_FOUND == "entity_not_found"
    assert const.ERROR_INVALID_ENTITY_DOMAIN == "invalid_entity_domain"
    assert const.ERROR_INVALID_INITIAL_VALUE == "invalid_initial_value"
    assert const.ERROR_INVALID_SESSION_VALUE == "invalid_session_value"
    assert const.ERROR_STOP_ABOVE_START_THRESHOLD == "stop_above_start_threshold"


@pytest.mark.parametrize(
    "file_path",
    [STRINGS_PATH, SV_TRANSLATIONS_PATH, EN_TRANSLATIONS_PATH],
)
def test_translation_files_have_required_sections_and_non_empty_leaves(
    file_path: Path,
) -> None:
    """Verifierar att strings.json och översättningsfiler har alla obligatoriska nycklar."""
    data = _load_json(file_path)

    assert set(data.keys()) == {"config", "options", "entity", "services"}

    expected_user_keys = {
        const.CONF_NAME,
        const.CONF_POWER_ENTITY,
        const.CONF_PRICE_ENTITY,
        const.CONF_SURCHARGE_ENTITY,
        const.CONF_ENABLE_SESSION_TRACKER,
        const.CONF_SESSION_START_THRESHOLD_W,
        const.CONF_SESSION_STOP_THRESHOLD_W,
        const.CONF_SESSION_FINISH_DELAY_MIN,
    }
    user_step = data["config"]["step"]["user"]
    assert set(user_step["data"].keys()) == expected_user_keys
    assert set(user_step["data_description"].keys()) == expected_user_keys
    assert set(data["config"]["error"].keys()) == {
        const.ERROR_INVALID_NAME,
        const.ERROR_ENTITY_NOT_FOUND,
        const.ERROR_INVALID_ENTITY_DOMAIN,
        const.ERROR_INVALID_SESSION_VALUE,
        const.ERROR_STOP_ABOVE_START_THRESHOLD,
    }

    expected_init_keys = {
        const.CONF_POWER_ENTITY,
        const.CONF_PRICE_ENTITY,
        const.CONF_SURCHARGE_ENTITY,
        const.CONF_INITIAL_ENERGY_KWH,
        const.CONF_INITIAL_COST_SEK,
        const.CONF_ENABLE_SESSION_TRACKER,
        const.CONF_SESSION_START_THRESHOLD_W,
        const.CONF_SESSION_STOP_THRESHOLD_W,
        const.CONF_SESSION_FINISH_DELAY_MIN,
    }
    init_step = data["options"]["step"]["init"]
    assert set(init_step["data"].keys()) == expected_init_keys
    assert set(init_step["data_description"].keys()) == expected_init_keys
    assert set(data["options"]["error"].keys()) == {
        const.ERROR_ENTITY_NOT_FOUND,
        const.ERROR_INVALID_ENTITY_DOMAIN,
        const.ERROR_INVALID_INITIAL_VALUE,
        const.ERROR_INVALID_SESSION_VALUE,
        const.ERROR_STOP_ABOVE_START_THRESHOLD,
    }

    assert set(data["entity"]["sensor"].keys()) == {
        "cost",
        "cost_incl_vat",
        "cost_rate_incl_vat",
        "energy",
        "total_power",
        "session_duration",
        "session_energy",
        "session_cost_incl_vat",
    }
    assert set(data["entity"]["binary_sensor"].keys()) == {"session_active"}
    assert set(data["entity"]["button"].keys()) == {"reset"}
    assert set(data["services"].keys()) == {const.SERVICE_RESET}
    assert set(data["services"][const.SERVICE_RESET].keys()) == {"name", "description"}

    leaves = _collect_leaf_paths(data)
    assert leaves
    for path, value in leaves.items():
        assert isinstance(value, str) and value.strip(), (
            f"Empty or non-string translation value at {path} in {file_path}"
        )


def test_translation_key_parity_and_localized_entity_names() -> None:
    """Verifierar nyckelparitet mellan strings.json, sv.json och en.json samt entitetsnamn."""
    strings = _load_json(STRINGS_PATH)
    sv = _load_json(SV_TRANSLATIONS_PATH)
    en = _load_json(EN_TRANSLATIONS_PATH)

    strings_leaves = _collect_leaf_paths(strings)
    sv_leaves = _collect_leaf_paths(sv)
    en_leaves = _collect_leaf_paths(en)

    assert set(strings_leaves.keys()) == set(sv_leaves.keys())
    assert set(strings_leaves.keys()) == set(en_leaves.keys())

    assert sv["entity"]["sensor"]["cost"]["name"] == "Kostnad"
    assert sv["entity"]["sensor"]["cost_incl_vat"]["name"] == "Kostnad (inkl. moms)"
    assert (
        sv["entity"]["sensor"]["cost_rate_incl_vat"]["name"]
        == "Kostnadstakt (inkl. moms)"
    )
    assert sv["entity"]["sensor"]["energy"]["name"] == "Energi"
    assert sv["entity"]["sensor"]["total_power"]["name"] == "Total effekt"
    assert sv["entity"]["sensor"]["session_duration"]["name"] == "Körningstid"
    assert sv["entity"]["sensor"]["session_energy"]["name"] == "Körning energi"
    assert (
        sv["entity"]["sensor"]["session_cost_incl_vat"]["name"]
        == "Körning kostnad (inkl. moms)"
    )
    assert sv["entity"]["binary_sensor"]["session_active"]["name"] == "Körning aktiv"
    assert sv["entity"]["button"]["reset"]["name"] == "Nollställ"

    assert en["entity"]["sensor"]["cost"]["name"] == "Cost"
    assert en["entity"]["sensor"]["cost_incl_vat"]["name"] == "Cost (incl. VAT)"
    assert (
        en["entity"]["sensor"]["cost_rate_incl_vat"]["name"] == "Cost rate (incl. VAT)"
    )
    assert en["entity"]["sensor"]["energy"]["name"] == "Energy"
    assert en["entity"]["sensor"]["total_power"]["name"] == "Total power"
    assert en["entity"]["sensor"]["session_duration"]["name"] == "Session duration"
    assert en["entity"]["sensor"]["session_energy"]["name"] == "Session energy"
    assert (
        en["entity"]["sensor"]["session_cost_incl_vat"]["name"]
        == "Session cost (incl. VAT)"
    )
    assert en["entity"]["binary_sensor"]["session_active"]["name"] == "Session active"
    assert en["entity"]["button"]["reset"]["name"] == "Reset"

    assert strings == en
    assert (
        sv["config"]["step"]["user"]["title"] != en["config"]["step"]["user"]["title"]
    )
    assert sv["services"]["reset"]["name"] != en["services"]["reset"]["name"]

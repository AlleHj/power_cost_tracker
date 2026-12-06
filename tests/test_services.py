# Version: 2026-12-05 - Tester för services.yaml och tjänsten power_cost_tracker.reset (Task 5 / AC-11, AC-14)
"""Tests for Power Cost Tracker services.yaml and reset service targeting."""

from __future__ import annotations

import ast
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import service, translation

from custom_components.power_cost_tracker.const import (
    ATTR_LAST_RESET,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    DOMAIN,
    SERVICE_RESET,
)
from tests.ha_compat import MockConfigEntry

COMPONENT_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "power_cost_tracker"
)
SERVICES_YAML_PATH = COMPONENT_DIR / "services.yaml"


def _setup_sources(hass: HomeAssistant, suffix: str, power_w: str, price: str) -> None:
    """Register source entities for an instance."""
    hass.states.async_set(
        f"sensor.power_{suffix}", power_w, {"unit_of_measurement": "W"}
    )
    hass.states.async_set(
        f"sensor.price_{suffix}", price, {"unit_of_measurement": "SEK/kWh"}
    )


async def _create_and_setup_instance(
    hass: HomeAssistant, name: str, suffix: str
) -> MockConfigEntry:
    """Create and set up a Power Cost Tracker config entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        data={
            CONF_NAME: name,
            CONF_POWER_ENTITY: f"sensor.power_{suffix}",
            CONF_PRICE_ENTITY: f"sensor.price_{suffix}",
        },
        options={},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


def _get_entity_ids(
    hass: HomeAssistant, entry: MockConfigEntry
) -> tuple[str, str, str]:
    """Returnerar (cost_entity_id, energy_entity_id, button_entity_id) för en instans."""
    ent_reg = er.async_get(hass)
    entries = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
    by_uid = {item.unique_id: item.entity_id for item in entries}
    return (
        by_uid[f"{entry.entry_id}_cost"],
        by_uid[f"{entry.entry_id}_energy"],
        by_uid[f"{entry.entry_id}_reset"],
    )


async def test_services_yaml_and_descriptions_valid(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
) -> None:
    """Verifierar att services.yaml följer Hassfest och exponerar tjänstebeskrivningar (AC-11)."""
    raw_services = yaml.safe_load(SERVICES_YAML_PATH.read_text(encoding="utf-8"))
    assert raw_services == {
        SERVICE_RESET: {
            "target": {
                "entity": {
                    "integration": DOMAIN,
                    "domain": ["sensor", "binary_sensor", "button"],
                },
            }
        }
    }

    _setup_sources(hass, "desc", "1000", "1.00")
    await _create_and_setup_instance(hass, "DescTest", "desc")

    descriptions = await service.async_get_all_descriptions(hass)
    assert DOMAIN in descriptions
    assert SERVICE_RESET in descriptions[DOMAIN]
    reset_desc = descriptions[DOMAIN][SERVICE_RESET]
    assert "target" in reset_desc
    assert reset_desc["target"]["entity"][0]["integration"] == DOMAIN
    assert reset_desc["target"]["entity"][0]["domain"] == [
        "sensor",
        "binary_sensor",
        "button",
    ]

    sv_trans = await translation.async_get_translations(
        hass, "sv", "services", [DOMAIN]
    )
    en_trans = await translation.async_get_translations(
        hass, "en", "services", [DOMAIN]
    )
    assert sv_trans[f"component.{DOMAIN}.services.{SERVICE_RESET}.name"]
    assert sv_trans[f"component.{DOMAIN}.services.{SERVICE_RESET}.description"]
    assert en_trans[f"component.{DOMAIN}.services.{SERVICE_RESET}.name"]
    assert en_trans[f"component.{DOMAIN}.services.{SERVICE_RESET}.description"]


async def test_all_component_python_files_present_with_version_header() -> None:
    """Verifierar att alla 7 Python-moduler finns, har # Version-huvud och docstrings (AC-10)."""
    py_files = sorted(COMPONENT_DIR.glob("*.py"))
    assert [path.name for path in py_files] == [
        "__init__.py",
        "binary_sensor.py",
        "button.py",
        "config_flow.py",
        "const.py",
        "coordinator.py",
        "sensor.py",
    ]
    version_pattern = re.compile(r"^# Version: \d{4}-\d{2}-\d{2} - .+")
    for path in py_files:
        source = path.read_text(encoding="utf-8")
        first_line = source.splitlines()[0]
        assert version_pattern.match(first_line), (
            f"Missing # Version header in {path.name}"
        )
        tree = ast.parse(source)
        assert ast.get_docstring(tree), f"Saknar moduldocstring i {path.name}"
        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node), (
                    f"Saknar docstring på {node.name} i {path.name}:{node.lineno}"
                )

    workflows_dir = Path(__file__).resolve().parent.parent / ".github" / "workflows"
    for wf_path in sorted(workflows_dir.glob("*.y*ml")):
        wf_text = wf_path.read_text(encoding="utf-8")
        wf_data = yaml.safe_load(wf_text)
        assert isinstance(wf_data, dict), wf_path.name
        assert "actions/checkout@v4" not in wf_text, wf_path.name
        assert "actions/setup-python@v5" not in wf_text, wf_path.name
        assert "softprops/action-gh-release@v1" not in wf_text, wf_path.name
        if "actions/upload-artifact@v4" in wf_text:
            assert 'FORCE_JAVASCRIPT_ACTIONS_TO_NODE24: "true"' in wf_text, wf_path.name
        assert "continue-on-error: true" not in wf_text, wf_path.name
        if "COMPONENT:" in wf_text:
            assert wf_data.get("env", {}).get("COMPONENT") == DOMAIN, wf_path.name
        if "hacs/action" in wf_text:
            assert "ignore: brands integration_categories" in wf_text, wf_path.name
        test_next_job = wf_data.get("jobs", {}).get("test-next")
        if test_next_job is not None:
            job_text = yaml.safe_dump(test_next_job)
            if "pytest-homeassistant-custom-component" in job_text and (
                "core.git@dev" in job_text or "core.git" in job_text
            ):
                # Alternativ b i AGENTS.md kräver verifierad kompatibilitetspatch
                assert "sitecustomize.py" in job_text, wf_path.name
        for job in wf_data.get("jobs", {}).values():
            matrix = job.get("strategy", {}).get("matrix", {})
            for py_ver in matrix.get("python-version", []):
                assert str(py_ver) not in ("3.12", "3.13"), (
                    f"Utgången Python-version {py_ver} i {wf_path.name}"
                )
            for step in job.get("steps", []):
                run_cmd = step.get("run", "")
                if "pytest " in run_cmd:
                    assert "exit 0" not in run_cmd, (
                        f"Maskerad exit 0 efter pytest i {wf_path.name}"
                    )

    hacs_path = Path(__file__).resolve().parent.parent / "hacs.json"
    hacs_data = yaml.safe_load(hacs_path.read_text(encoding="utf-8"))
    assert isinstance(hacs_data, dict)
    assert isinstance(hacs_data.get("homeassistant"), str)
    assert hacs_data["homeassistant"].startswith("2026.")


async def test_reset_service_by_entity_id_deduplicates_and_finalizes_interval(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-11 reset service targeted by single or multiple entity_ids on same entry."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _setup_sources(hass, "a", "2000", "2.00")
    _setup_sources(hass, "b", "1000", "1.00")

    entry_a = await _create_and_setup_instance(hass, "Apparat A", "a")
    entry_b = await _create_and_setup_instance(hass, "Apparat B", "b")

    cost_a, energy_a, button_a = _get_entity_ids(hass, entry_a)
    cost_b, energy_b, _ = _get_entity_ids(hass, entry_b)

    # Accumulate 30 minutes -> A: 1.0 kWh / 2.0 SEK; B: 0.5 kWh / 0.5 SEK
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.power_a", "2000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.power_b", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    # Target all three entities of Apparat A at once: async_reset must run exactly once
    # and perform final partial integration (15 min @ 2000 W, 2 SEK/kWh -> +0.5 kWh / +1.0 SEK) before zeroing.
    freezer.tick(timedelta(minutes=15))
    pre_reset_totals: list[tuple[float, float]] = []
    orig_integrate_until = entry_a.runtime_data._integrate_until

    def _capture_integrate(current_time: datetime) -> None:
        orig_integrate_until(current_time)
        pre_reset_totals.append(
            (
                entry_a.runtime_data.total_energy_kwh,
                entry_a.runtime_data.total_cost_sek,
            )
        )

    with (
        patch.object(
            entry_a.runtime_data, "_integrate_until", side_effect=_capture_integrate
        ),
        patch.object(
            entry_a.runtime_data, "async_reset", wraps=entry_a.runtime_data.async_reset
        ) as reset_spy,
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RESET,
            target={"entity_id": [cost_a, energy_a, button_a]},
            blocking=True,
        )
        assert reset_spy.await_count == 1
    await hass.async_block_till_done()

    assert pre_reset_totals[-1][0] == pytest.approx(1.5)
    assert pre_reset_totals[-1][1] == pytest.approx(3.0)

    expected_reset = datetime(2026, 12, 5, 10, 45, 0, tzinfo=UTC)
    cost_a_state = hass.states.get(cost_a)
    energy_a_state = hass.states.get(energy_a)
    assert cost_a_state is not None and energy_a_state is not None
    assert float(cost_a_state.state) == 0.0
    assert float(energy_a_state.state) == 0.0
    assert cost_a_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()
    assert energy_a_state.attributes[ATTR_LAST_RESET] == expected_reset.isoformat()

    # Apparat B must remain untouched and keep accumulating on its next state change
    hass.states.async_set("sensor.power_b", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_b).state) == pytest.approx(0.75)  # type: ignore[union-attr]
    assert float(hass.states.get(cost_b).state) == pytest.approx(0.75)  # type: ignore[union-attr]

    # Single entity_id targeting energy sensor only also resets both sensors of A
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.power_a", "1000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(energy_a).state) == pytest.approx(1.0)  # type: ignore[union-attr]

    freezer.tick(timedelta(minutes=10))
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RESET,
        target={"entity_id": energy_a},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert float(hass.states.get(cost_a).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(energy_a).state) == 0.0  # type: ignore[union-attr]


async def test_reset_service_by_device_id(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-11 reset service targeted by device_id resets only that device."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _setup_sources(hass, "a", "1500", "2.00")
    _setup_sources(hass, "b", "1000", "2.00")

    entry_a = await _create_and_setup_instance(hass, "Device A", "a")
    entry_b = await _create_and_setup_instance(hass, "Device B", "b")

    cost_a, energy_a, _ = _get_entity_ids(hass, entry_a)
    cost_b, energy_b, _ = _get_entity_ids(hass, entry_b)

    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.power_a", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.power_b", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(cost_b).state) == pytest.approx(2.0)  # type: ignore[union-attr]

    dev_reg = dr.async_get(hass)
    device_a = dev_reg.async_get_device_by_identifier(
        (DOMAIN, entry_a.entry_id), entry_a.entry_id
    )
    assert device_a is not None

    freezer.tick(timedelta(minutes=15))
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RESET,
        target={"device_id": device_a.id},
        blocking=True,
    )
    await hass.async_block_till_done()

    expected_reset = datetime(2026, 12, 5, 11, 15, 0, tzinfo=UTC).isoformat()
    assert float(hass.states.get(cost_a).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(energy_a).state) == 0.0  # type: ignore[union-attr]
    assert hass.states.get(cost_a).attributes[ATTR_LAST_RESET] == expected_reset  # type: ignore[union-attr]
    assert hass.states.get(energy_a).attributes[ATTR_LAST_RESET] == expected_reset  # type: ignore[union-attr]

    # Device B was not reset (its last_reset is unchanged and heartbeat kept integrating 15 min @ 500 W -> +0.125 kWh / +0.25 SEK)
    cost_b_state = hass.states.get(cost_b)
    energy_b_state = hass.states.get(energy_b)
    assert cost_b_state is not None and energy_b_state is not None
    assert float(cost_b_state.state) == pytest.approx(2.25)
    assert float(energy_b_state.state) == pytest.approx(1.125)
    assert (
        cost_b_state.attributes[ATTR_LAST_RESET]
        == datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC).isoformat()
    )
    assert (
        energy_b_state.attributes[ATTR_LAST_RESET]
        == datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC).isoformat()
    )


async def test_reset_service_by_area_id_resets_only_matching_area_and_domain(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-11 reset service targeted by area_id resets all instances in that area."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _setup_sources(hass, "a", "1000", "2.00")
    _setup_sources(hass, "b", "2000", "2.00")
    _setup_sources(hass, "c", "3000", "2.00")

    entry_a = await _create_and_setup_instance(hass, "Kök 1", "a")
    entry_b = await _create_and_setup_instance(hass, "Kök 2", "b")
    entry_c = await _create_and_setup_instance(hass, "Garage", "c")

    area_reg = ar.async_get(hass)
    kitchen = area_reg.async_create("Kök")
    garage = area_reg.async_create("Garage")

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)

    for entry, area in ((entry_a, kitchen), (entry_b, kitchen), (entry_c, garage)):
        dev = dev_reg.async_get_device_by_identifier(
            (DOMAIN, entry.entry_id), entry.entry_id
        )
        assert dev is not None
        dev_reg.async_update_device(dev.id, area_id=area.id)

    # Add an unrelated domain entry/entity in the same area to ensure it is safely ignored
    other_entry = MockConfigEntry(domain="other_domain", title="Other", data={})
    other_entry.add_to_hass(hass)
    other_dev = dev_reg.async_get_or_create(
        config_entry_id=other_entry.entry_id,
        identifiers={("other_domain", "dev1")},
        name="Other Device",
    )
    dev_reg.async_update_device(other_dev.id, area_id=kitchen.id)
    ent_reg.async_get_or_create(
        "sensor",
        "other_domain",
        "other_1",
        config_entry=other_entry,
        device_id=other_dev.id,
    )

    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.power_a", "500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.power_b", "500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.power_c", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    cost_a, energy_a, _ = _get_entity_ids(hass, entry_a)
    cost_b, energy_b, _ = _get_entity_ids(hass, entry_b)
    cost_c, energy_c, _ = _get_entity_ids(hass, entry_c)

    assert float(hass.states.get(cost_c).state) == pytest.approx(6.0)  # type: ignore[union-attr]

    freezer.tick(timedelta(minutes=10))
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RESET,
        target={"area_id": kitchen.id},
        blocking=True,
    )
    await hass.async_block_till_done()

    expected_reset = datetime(2026, 12, 5, 11, 10, 0, tzinfo=UTC).isoformat()
    for cost_id, energy_id in ((cost_a, energy_a), (cost_b, energy_b)):
        assert float(hass.states.get(cost_id).state) == 0.0  # type: ignore[union-attr]
        assert float(hass.states.get(energy_id).state) == 0.0  # type: ignore[union-attr]
        assert hass.states.get(cost_id).attributes[ATTR_LAST_RESET] == expected_reset  # type: ignore[union-attr]
        assert hass.states.get(energy_id).attributes[ATTR_LAST_RESET] == expected_reset  # type: ignore[union-attr]

    # Garage entry must remain untouched (last_reset unchanged; heartbeat kept integrating 10 min @ 500 W -> +1/12 kWh, +1/6 SEK)
    cost_c_state = hass.states.get(cost_c)
    energy_c_state = hass.states.get(energy_c)
    assert cost_c_state is not None and energy_c_state is not None
    assert float(cost_c_state.state) == pytest.approx(6.0 + (1.0 / 6.0))
    assert float(energy_c_state.state) == pytest.approx(3.0 + (1.0 / 12.0))
    assert (
        cost_c_state.attributes[ATTR_LAST_RESET]
        == datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC).isoformat()
    )
    assert (
        energy_c_state.attributes[ATTR_LAST_RESET]
        == datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC).isoformat()
    )


async def test_reset_service_ignores_unloaded_or_non_matching_targets(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-11 reset service safely ignores unloaded entries and unmatched targets."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _setup_sources(hass, "loaded", "1000", "2.00")
    _setup_sources(hass, "unloaded", "1000", "2.00")

    loaded_entry = await _create_and_setup_instance(hass, "Loaded", "loaded")
    unloaded_entry = await _create_and_setup_instance(hass, "Unloaded", "unloaded")

    cost_loaded, _, _ = _get_entity_ids(hass, loaded_entry)
    cost_unloaded, _, _ = _get_entity_ids(hass, unloaded_entry)

    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.power_loaded", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert float(hass.states.get(cost_loaded).state) == pytest.approx(2.0)  # type: ignore[union-attr]

    assert await hass.config_entries.async_unload(unloaded_entry.entry_id)
    await hass.async_block_till_done()

    # Target unloaded entity, source entity from another domain, and nonexistent entity/device/area -> no error, loaded entry untouched
    await hass.services.async_call(
        DOMAIN,
        SERVICE_RESET,
        target={
            "entity_id": [
                cost_unloaded,
                "sensor.power_loaded",
                "sensor.does_not_exist",
            ],
            "device_id": "non_existent_device_id",
            "area_id": "non_existent_area_id",
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert float(hass.states.get(cost_loaded).state) == pytest.approx(2.0)  # type: ignore[union-attr]


async def test_reset_service_deduplicates_combined_entity_device_area_targets(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-11 combined entity_id, device_id, and area_id targets call async_reset once."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _setup_sources(hass, "combo", "1000", "2.00")
    entry = await _create_and_setup_instance(hass, "Combo", "combo")
    cost_id, energy_id, button_id = _get_entity_ids(hass, entry)

    area_reg = ar.async_get(hass)
    room = area_reg.async_create("Vardagsrum")
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get_device_by_identifier(
        (DOMAIN, entry.entry_id), entry.entry_id
    )
    assert device is not None
    dev_reg.async_update_device(device.id, area_id=room.id)

    freezer.tick(timedelta(minutes=30))
    with patch.object(
        entry.runtime_data, "async_reset", wraps=entry.runtime_data.async_reset
    ) as reset_spy:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RESET,
            target={
                "entity_id": [cost_id, energy_id, button_id],
                "device_id": device.id,
                "area_id": room.id,
            },
            blocking=True,
        )
        assert reset_spy.await_count == 1
    await hass.async_block_till_done()

    assert float(hass.states.get(cost_id).state) == 0.0  # type: ignore[union-attr]
    assert float(hass.states.get(energy_id).state) == 0.0  # type: ignore[union-attr]

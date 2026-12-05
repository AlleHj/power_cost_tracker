STATUS: APPROVED

# Version: 2026-12-05 - QA-rapport för Task 5 (Domäntjänst, måluppslag och slutverifiering)

## Sammanfattning
Verifiering av **Task 5: Domäntjänst (`services.yaml`), måluppslag och slutverifiering** (`AC-11`, `AC-14` samt `AGENTS.md`) har genomförts mot `docs/SPEC.md` och `docs/TASKS.md`. Samtliga acceptanskriterier, tjänstebeskrivningar, HACS-metadata, versionsstämplar och kodkvalitetskontroller uppfylls utan anmärkning.

## Granskade filer
- `custom_components/power_cost_tracker/services.yaml`:
  - Giltig YAML som passerar Home Assistants tjänsteregister (`async_get_all_descriptions`) och definierar `reset` med `target` för `entity` (`integration: power_cost_tracker`, `domain: ["sensor", "button"]`) samt `device` (`integration: power_cost_tracker`), vilket i Home Assistants target-selektor möjliggör val av entiteter, enheter och områden (`area`).
  - Matchar översättningsnycklarna under `services.reset` (`name`, `description`) i `strings.json`, `translations/sv.json` och `translations/en.json`.
- `custom_components/power_cost_tracker/__init__.py`:
  - **`AC-11`:** Registrerar `power_cost_tracker.reset` i `async_setup`, löser ut träffade `ConfigEntry`-ID:n via `await service.async_extract_config_entry_ids(call)` (stödjer `entity_id`, `device_id` och `area_id` med deduplicering), kontrollerar att respektive post tillhör `DOMAIN` och har status `ConfigEntryState.LOADED`, samt anropar `await typed_entry.runtime_data.async_reset()` exakt en gång per träffad instans.
  - **`AC-14`:** Använder `type PowerCostTrackerConfigEntry = ConfigEntry[PowerCostTrackerCoordinator]` och `entry.runtime_data`, registrerar coordinator-nedstängning och `OptionsFlow`-lyssnare med `entry.async_on_unload(...)` samt inleds med `# Version: 2026-12-05 - ...`.
- Samtliga `.py`-filer i `custom_components/power_cost_tracker/` (`__init__.py`, `button.py`, `config_flow.py`, `const.py`, `coordinator.py`, `sensor.py`) inleds med `# Version: YYYY-MM-DD - ...` och `hacs.json` + `manifest.json` uppfyller HACS- och specifikationskraven.

## Skapade/uppdaterade testfiler
- `tests/test_services.py`: 7 tester (`hass`, `MockConfigEntry`, `area_registry`, `device_registry`, `entity_registry`, `service.async_get_all_descriptions`, `translation.async_get_translations`, `freezer`) som verifierar:
  - `services.yaml` struktur, laddning via `async_get_all_descriptions` samt svenska/engelska tjänsteöversättningar.
  - Att samtliga 6 `.py`-moduler i `custom_components/power_cost_tracker/` existerar och inleds med giltig `# Version: YYYY-MM-DD - ...`-rad.
  - `power_cost_tracker.reset` riktad mot enskild `entity_id` och flera `entity_id` på samma enhet (verifierar sista delberäkning före nollställning, nollställning till `0.0`, uppdaterad `last_reset` och exakt ett anrop till `async_reset()`).
  - `power_cost_tracker.reset` riktad mot `device_id` (nollställer endast träffad enhet och lämnar övriga enheter och deras `last_reset` orörda).
  - `power_cost_tracker.reset` riktad mot `area_id` (nollställer alla `power_cost_tracker`-enheter i området, ignorerar andra domäner i samma område och lämnar enheter i andra områden orörda).
  - Kombinerat mål med `entity_id` + `device_id` + `area_id` på samma instans dedupliceras till exakt ett `async_reset()`-anrop.
  - Oladdade instanser, främmande entiteter och icke-existerande mål (`entity_id`, `device_id`, `area_id`) hanteras utan fel.

## Verifieringsresultat
- `pytest tests/ -v --cov=custom_components.power_cost_tracker --cov-report=term-missing`: **97 passed** (0 failed, 0 skipped), total kodtäckning **99 %**:
  - `custom_components/power_cost_tracker/__init__.py`: 34 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/button.py`: 19 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/config_flow.py`: 102 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/const.py`: 26 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/coordinator.py`: 204 stmts, 1 miss (**99 %**, rad 66: `raw_value is None`-guard)
  - `custom_components/power_cost_tracker/sensor.py`: 111 stmts, 1 miss (**99 %**, rad 143: abstrakt `NotImplementedError`)
- `ruff check custom_components/ tests/`: **All checks passed!**
- `ruff format --check custom_components/ tests/`: **13 files already formatted**
- `mypy custom_components/power_cost_tracker`: **Success: no issues found in 6 source files**

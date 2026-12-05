# Version: 2026-12-05 - Nedbruten implementationsplan för Power Cost Tracker

Detta dokument uppdateras initialt av `producer` och bockas av löpande av `build-team` när `tester` har satt `STATUS: APPROVED` i `docs/QA_REPORT.md`.

## Delmål (strikt byggordning)

- [x] **Task 1: Grundskelett, metadata och översättningar**
  - Uppdatera `custom_components/power_cost_tracker/manifest.json` (`integration_type: "helper"`, `iot_class: "calculated"`).
  - Skapa `custom_components/power_cost_tracker/const.py` med domän, plattformar, konfigurationsnycklar, `HEARTBEAT_INTERVAL_SECONDS = 60` och tjänstnamn.
  - Skapa `custom_components/power_cost_tracker/strings.json`, `translations/sv.json` och `translations/en.json` för `config`, `options`, `entity` och `services`.
  - Täcker: `AC-1`.

- [x] **Task 2: `ConfigFlow` och `OptionsFlow`**
  - Skapa `custom_components/power_cost_tracker/config_flow.py` med `ConfigFlow` (`name`, `power_entity`, `price_entity`, valfri `surcharge_entity`) och `OptionsFlow` (byte/rensning av källentiteter utan dataförlust).
  - Implementera `EntitySelector` (`domain=["sensor", "input_number"]`) och validering (`invalid_name`, `entity_not_found`, `invalid_entity_domain`).
  - Täcker: `AC-2`, `AC-3`.

- [x] **Task 3: Beräkningsmotor (`coordinator.py`) och integrationens livscykel (`__init__.py`)**
  - Skapa `custom_components/power_cost_tracker/coordinator.py` med vänster Riemann-summa, enhetsnormalisering (`W`/`kW`, `öre`/`ore`/`c/` vs `SEK`/`kr`), 60 s heartbeat vid `P != 0`, pausade skrivningar vid `0 W`, stöd för negativa priser/effekter, defensiv hantering av `unavailable`/`unknown`/icke-numeriska värden samt `async_reset()`.
  - Skapa `custom_components/power_cost_tracker/__init__.py` med `PowerCostTrackerConfigEntry`, `entry.runtime_data`, `entry.async_on_unload`, `OptionsFlow`-uppdateringslyssnare och grundregistrering av `power_cost_tracker.reset`.
  - Täcker: `AC-5`, `AC-6`, `AC-7`, `AC-8`, `AC-12`, `AC-14`.

- [x] **Task 4: Sensor- och knappplattformar (`sensor.py` & `button.py`)**
  - Skapa `custom_components/power_cost_tracker/sensor.py` med `RestoreSensor` för `cost` (`SEK`, `monetary`, `total`, precision 2) och `energy` (`kWh`, `energy`, `total`, precision 3), `DeviceInfo`, `last_reset` och `extra_state_attributes`.
  - Skapa `custom_components/power_cost_tracker/button.py` med nollställningsknapp (`reset`) kopplad till `coordinator.async_reset()`.
  - Täcker: `AC-4`, `AC-9`, `AC-10`, `AC-13`.

- [x] **Task 5: Domäntjänst (`services.yaml`), måluppslag och slutverifiering**
  - Skapa `custom_components/power_cost_tracker/services.yaml` för `power_cost_tracker.reset` med `target` för `device`, `entity` och `area`.
  - Slutför och verifiera mållogiken i `__init__.py` för `power_cost_tracker.reset` samt kontrollera HACS-kompatibilitet, versionsstämplar, `pytest`, `ruff check`, `ruff format --check` och `mypy`.
  - Täcker: `AC-11`, `AC-14`.

- [x] **Task 6: Kostnadssensor inklusive 25 % moms (`cost_incl_vat`)**
  - Lägg till `VAT_MULTIPLIER = 1.25` i `custom_components/power_cost_tracker/const.py` samt översättningsnyckeln `cost_incl_vat` i `strings.json` (`"Cost (incl. VAT)"`), `translations/en.json` (`"Cost (incl. VAT)"`) och `translations/sv.json` (`"Kostnad (inkl. moms)"`).
  - Utöka `custom_components/power_cost_tracker/coordinator.py` med defensiva momsegenskaper/hjälpfunktioner (`total_cost_incl_vat_sek`, `total_price_incl_vat_sek_per_kwh`, `cost_rate_incl_vat_sek_per_hour`, spårning av `cost_restored`) utan att ändra befintliga egenskaper exklusive moms.
  - Lägg till `PowerCostTrackerCostInclVatSensor` i `custom_components/power_cost_tracker/sensor.py` (`SensorDeviceClass.MONETARY`, `SensorStateClass.TOTAL`, `SEK`, precision `2`, `unique_id="{entry_id}_cost_incl_vat"`, `RestoreSensor` och synkroniserad nollställning) med svenska docstrings/kommentarer.
  - Uppdatera `README.md` på svenska med den nya sensorn `sensor.<namn>_kostnad_inkl_moms`, uppdatera och utöka tester i `tests/` samt verifiera `hassfest`, `ruff`, `mypy` och `pytest` (0 fel, 0 warnings).
  - Täcker: `AC-4`, `AC-8`, `AC-9`, `AC-10`, `AC-11`, `AC-13`, `AC-14`, `AC-15`.

- [x] **Task 7: Historiska startvärden i `OptionsFlow` (`initial_energy_kwh`, `initial_cost_sek`)**
  - Lägg till `CONF_INITIAL_ENERGY_KWH`, `CONF_INITIAL_COST_SEK` och `ERROR_INVALID_INITIAL_VALUE` i `const.py` samt motsvarande översättningar i `strings.json`, `translations/sv.json` och `translations/en.json`.
  - Utöka `PowerCostTrackerOptionsFlow` i `config_flow.py` med `NumberSelector`-fält för startenergi (`kWh`) och startkostnad exkl. moms (`SEK`), validering samt förifyllning med `0.0` som standardvärde.
  - Utöka `coordinator.py` och `__init__.py` med `resolve_initial_values`, `apply_initial_values` (adderar diffen ovanpå pågående mätning utan dubbelräkning vid omstart/omladdning) samt nollställning av startvärdesfälten i `entry.options` vid `async_reset()`.
  - Uppdatera `README.md` på svenska, skriv/uppdatera heltäckande tester i `tests/` och verifiera `hassfest`, `ruff`, `mypy` och `pytest` (0 fel, 0 warnings).
  - Täcker: `AC-3`, `AC-10`, `AC-11`, `AC-13`, `AC-14`, `AC-15`, `AC-16`.

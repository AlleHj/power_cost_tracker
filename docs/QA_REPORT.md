STATUS: APPROVED

# Version: 2026-12-05 - Slutlig QA-rapport för Task 7 (Startvärden i OptionsFlow)

## Sammanfattning
De två nya inställningsfälten **Startvärde energi (kWh)** (`initial_energy_kwh`) och **Startvärde kostnad exkl. moms (SEK)** (`initial_cost_sek`) i `OptionsFlow` har implementerats och verifierats genom hela QA-kedjan. Samtliga krav (`AC-1`–`AC-16`) och verifieringskommandon passerar med **0 fel** och **0 warnings**.

## Verifierade leveranser
1. **`OptionsFlow` & Översättningar (`config_flow.py`, `const.py`, `strings.json`, `translations/*.json`):**
   - Båda fälten använder `NumberSelector` (`BOX`, `step="any"`, `min=0.0`, enheterna `kWh` respektive `SEK`) och förifylls med `0.0` som standardvärde.
   - Validering hanterar tomma strängar/kommatecken och stoppar negativa eller icke-numeriska värden med felnyckeln `invalid_initial_value`.
2. **Addition efter påbörjad mätning, momsberäkning & omstart (`coordinator.py`, `__init__.py`):**
   - När startvärden läggs in eller ändras efter att mätning redan påbörjats beräknar `apply_initial_values()` mellanskillnaden (`nytt - gammalt`) och adderar den direkt ovanpå pågående totaler utan att tappa pågående intervall.
   - `PowerCostTrackerCostInclVatSensor` räknar automatiskt ut beloppet inklusive 25 % moms från den uppdaterade totalkostnaden exkl. moms (`* 1.25`).
   - Vid efterföljande `OptionsFlow`-sparning utan ändrade startvärden eller vid omstart med `RestoreSensor` sker ingen dubbelräkning.
3. **Nollställning (`async_reset()`):**
   - Vid nollställning via nollställningsknappen eller tjänsten `power_cost_tracker.reset` nollställs samtliga tre sensorer (`cost`, `cost_incl_vat`, `energy`) samt både `initial_energy_kwh` och `initial_cost_sek` i koordinatorn och `entry.options` till `0.0`.
4. **Svensk dokumentation & kodstandard:**
   - `README.md` uppdaterad på svenska; alla moduler, klasser, metoder och funktioner har svenska docstrings och förklarande inline-kommentarer vid komplex logik.

## Resultat från obligatoriska verifieringskommandon
- **Hassfest:** `Integrations: 1`, `Invalid integrations: 0`
- **HACS & JSON-kontroll:** Godkänd (`exit code 0`)
- **Workflow YAML-syntax:** Godkänd för samtliga 5 workflow-filer
- **`ruff check .`:** `All checks passed!`
- **`ruff format --check custom_components/ tests/`:** `14 files already formatted`
- **`mypy custom_components/`:** `Success: no issues found in 6 source files`
- **`pytest tests/ -v --cov=custom_components --cov-report=term-missing`:** **101 passed**, **0 warnings**, total kodtäckning **98 %**:
  - `custom_components/power_cost_tracker/__init__.py`: 39 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/button.py`: 19 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/config_flow.py`: 149 stmts, 5 miss (**97 %**)
  - `custom_components/power_cost_tracker/const.py`: 32 stmts, 0 miss (**100 %**)
  - `custom_components/power_cost_tracker/coordinator.py`: 304 stmts, 10 miss (**97 %**)
  - `custom_components/power_cost_tracker/sensor.py`: 130 stmts, 1 miss (**99 %**)

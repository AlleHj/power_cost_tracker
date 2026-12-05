# Version: 2026-12-05 - Globala projektregler för Home Assistant Custom Components och AI-agenter

## Projektöversikt och dynamisk domänidentifiering
Detta repo innehåller en Home Assistant Custom Component placerad under `custom_components/<domain>/`.
- Identifiera alltid aktivt `<domain>` genom att kontrollera mappnamnet under `custom_components/` eller domännamnet som anges i `docs/SPEC.md` / `manifest.json`.
- Utveckling och verifiering sker i en isolerad Home Assistant Dev Container med körning från projektets rotmapp.

## Rollisolering, modellval och filbehörigheter
Arbetet utförs av tre specialiserade roller styrda av orkestreraren (`.agents/skills/build-team/SKILL.md`):
- **Arkitekt (`.agents/agents/architect/agent.md`):** Äger `docs/SPEC.md` och skapar uppgifter i `docs/TASKS.md` (inklusive ett sista delmål för svensk `README.md` och kontroll av `LICENSE`). Får ALDRIG skapa eller redigera filer i `custom_components/`, `tests/`, `README.md` eller `LICENSE`. Rekommenderad modellnivå: tung resonemangsmodell (t.ex. Gemini 4 Neon / Hydrogen High) vid krav- och arkitekturarbete.
- **Utvecklare (`.agents/agents/developer/agent.md`):** Äger `custom_components/<domain>/`, `hacs.json`, `README.md` samt `LICENSE`. Får ALDRIG redigera `docs/SPEC.md` eller `tests/`. Rekommenderad modellnivå: stark kodmodell (t.ex. Gemini 4 Neon / Claude Sonnet 5.5) vid ny kod, snabb/balanserad modell (t.ex. Gemini 4 Carbon) vid mindre fixar och dokumentation.
- **Testare (`.agents/agents/tester/agent.md`):** Äger `tests/` och `docs/QA_REPORT.md`. Får ALDRIG redigera filer i `custom_components/`, `README.md`, `LICENSE` eller `docs/SPEC.md`. Rekommenderad modellnivå: snabb/balanserad modell (t.ex. Gemini 4 Carbon) för tester, `pytest`/`ruff`/`mypy` samt granskning av kodkommentarer, `README.md` och `LICENSE`; växla upp till tung modell vid svårfångade buggar.

## Tekniska krav för Home Assistant (2026-standard)
1. **Asynkron arkitektur:** All kod ska vara 100 % asynkron och fri från blockerande I/O i händelseloopen (`hass.async_add_executor_job` om synkrona bibliotek är oundvikliga). Använd `@callback` för synkrona tillstånds- och händelselyssnare.
2. **Runtime Data & Typning:** Använd strikt Python-typning och `entry.runtime_data` med en typad `type <Integration>ConfigEntry = ConfigEntry[...]` istället för otypade uppslagsverk i `hass.data[DOMAIN]`.
3. **Koordinering & Defensiv tillståndshantering:** Använd `DataUpdateCoordinator` vid pollning/API-anrop eller händelsestyrda lyssnare vid lokala beräkningar. Hantera alltid `STATE_UNAVAILABLE`, `STATE_UNKNOWN`, nätverksfel och icke-numeriska värden defensivt.
4. **Tillståndsåterställning & Livscykel:** Tillstånd som ska överleva omstart hanteras via `RestoreEntity` / `RestoreSensor`. Alla lyssnare och timers ska registreras med `entry.async_on_unload(...)` så att omladdning och borttagning städar upp utan minnesläckor.
5. **Entitetsstandard:** Använd `_attr_has_entity_name = True`, korrekta `DeviceClass`, `StateClass`, `unique_id`, `DeviceInfo` samt fullständiga och synkroniserade språkfiler i `strings.json`, `translations/en.json` och `translations/sv.json`.
6. **Versionsstämpel & Svenska kodkommentarer:**
   - Varje Python-fil ska högst upp inledas med `# Version: YYYY-MM-DD - Kort beskrivning av ändring`.
   - **Svenska docstrings och kommentarer:** Samtliga moduler, klasser, metoder och funktioner i Python-koden SKA ha tydliga docstrings (`"""..."""`) på **svenska** som förklarar vad funktionen gör, viktiga inparametrar och returvärden. Vid komplex logik (t.ex. matematiska beräkningar, tidsintegrering, enhetskonvertering, tillståndsövergångar och kantfallshantering) SKA förklarande inline-kommentarer (`# ...`) på **svenska** skrivas som förklarar hur och varför koden gör som den gör.
7. **Slutdokumentation (`README.md`) & Licens (`LICENSE`):** När koden är färdigutvecklad ska `README.md` i projektroten vara skriven på svenska (vad komponenten är, hur den fungerar och vilka funktioner som finns) och `LICENSE` ska finnas i projektroten med komplett `MIT License`-standardtext, aktuellt årtal (t.ex. `2026`) och rättighetsinnehavare (`AlleHj`, eller det GitHub-namn som framgår av repot/manifestet).

## Verifieringskommandon i Dev Container
Kör alltid dessa kommandon från projektets rotmapp:
- Enhetstester och täckning: `pytest tests/ -v --cov=custom_components --cov-report=term-missing`
- Linting: `ruff check custom_components/ tests/`
- Formateringskontroll: `ruff format --check custom_components/ tests/`
- Statisk typkontroll: `mypy custom_components/`
---
# Version: 2026-12-05 - Generell autonom orkestrerare för Home Assistant Custom Components
name: build-team
description: Kör ett autonomt utvecklingsteam med Arkitekt, Utvecklare och Testare som specificerar, kodar (med svenska kommentarer), validerar med Hassfest/CI, dokumenterar (README.md på svenska + LICENSE) och verifierar valfri Home Assistant Custom Component tills allt är 100 % godkänt.
---

# Orkestrerare: Autonomt Home Assistant-team

När användaren aktiverar denna färdighet leder du hela utvecklingskedjan från idé till färdigverifierad, Hassfest-godkänd och svenskspråkigt dokumenterad Home Assistant Custom Component (`custom_components/<domain>/`) via rollerna i `.agents/agents/`. Om din körmiljö saknar stöd för externa subagenter (eller om subagent-anrop stannar på *Waiting for subagent*), växlar du roll sekventiellt direkt i samma instans och respekterar varje rolls filförbud i `AGENTS.md` till 100 %.

## Modellstrategi
- **Arkitekt (`architect`):** Tung resonemangsmodell (t.ex. Gemini 4 Neon / Hydrogen High) när specifikation och delmål tas fram.
- **Utvecklare (`developer`):** Stark kodmodell vid ny implementation; vid mindre buggfixar samt uppdatering av `README.md`, `LICENSE` och `.github/workflows/` räcker en snabb/balanserad modell (t.ex. Gemini 4 Carbon).
- **Testare (`tester`):** Snabb/balanserad modell (t.ex. Gemini 4 Carbon) för tester, kommandokörning (`hassfest`, `pytest`, `ruff`, `mypy`) samt granskning av kodkommentarer, CI-workflows, `README.md` och `LICENSE`; växla till tyngre modell vid svåra fel.

## Tillståndsmaskin (Utförs i strikt ordning)

### Fas 1: Kravfrysning med `architect` (Enda manuella kontrollpunkten)
1. Läs `.agents/agents/architect/agent.md`.
2. Granska befintligt repo och `docs/SPEC.md`. Om kravspecifikation saknas eller något avgörande är oklart: agera som `architect`, ställ korta kontrollfrågor på svenska och invänta användarens svar.
3. När kraven är klara: Låt `architect` skriva/komplettera `docs/SPEC.md` med fullständig arkitektur och numrerade acceptanskriterier (inklusive svenska kodkommentarer, Hassfest-/CI-krav, svensk `README.md` och giltig `LICENSE`) samt skapa den nedbrutna checklistan i `docs/TASKS.md` (där sista uppgiften alltid omfattar svensk `README.md`, kontroll av `LICENSE` samt granskning av `hacs.json` och `.github/workflows/`).
4. Övergå därefter **omedelbart och helt autonomt** till Fas 2 utan att vänta på användaren mellan delmålen.

### Fas 2: Autonom Utvecklings- och QA-loop
Upprepa följande loop för varje omarkerad uppgift (`- [ ]`) i `docs/TASKS.md` (eller vid efterkontroll när `tester` hittar nya fel) i tur och ordning:

1. Sätt räknaren `forsok = 0` för den aktuella uppgiften.
2. **Kör `developer` (`.agents/agents/developer/agent.md`):**
   - Läser `docs/SPEC.md`, den aktuella uppgiften i `docs/TASKS.md` samt eventuell felrapport i `docs/QA_REPORT.md` och utför arbetet inom sina tillåtna filer (`custom_components/<domain>/`, `hacs.json`, `.github/workflows/`, `README.md`, `LICENSE`).
3. **Kör `tester` (`.agents/agents/tester/agent.md`):**
   - Granskar leveransen och svenska kodkommentarer mot `docs/SPEC.md` och `AGENTS.md`, kör enhetstester och samtliga CI-kommandon (`hassfest`, HACS-JSON, `ruff check .`, `ruff format --check`, `mypy`, `pytest`) samt granskar `README.md`, `LICENSE` och `.github/workflows/`, och uppdaterar `docs/QA_REPORT.md` med `STATUS: APPROVED` eller `STATUS: REJECTED`.
4. **Utvärdera `docs/QA_REPORT.md`:**
   - Om `STATUS: APPROVED`: Markera den aktuella uppgiften som klar (`- [x]`) i `docs/TASKS.md` och gå direkt vidare till nästa `- [ ]` i `docs/TASKS.md`.
   - Om `STATUS: REJECTED`: Öka `forsok` med 1.
     - Om `forsok` är mindre än 5: Loopa **omedelbart** tillbaka till punkt 2 (`developer`) så att felen i `docs/QA_REPORT.md` åtgärdas automatiskt utan att fråga användaren.
     - **Säkerhetsspärr (Circuit Breaker):** Om `forsok` når 5 misslyckade försök i rad på samma uppgift, avbryt loopen och presentera en tydlig sammanfattning av felet i `docs/QA_REPORT.md` för användaren.

### Fas 3: Slutkontroll och leverans
När samtliga punkter i `docs/TASKS.md` är markerade med `- [x]` och `docs/QA_REPORT.md` visar `STATUS: APPROVED`:
1. Kör en sista samlad verifiering av samtliga kommandon i `AGENTS.md` (`hassfest`, HACS-JSON, `ruff check .`, `ruff format --check`, `mypy`, `pytest`) och kontrollera att svenska kodkommentarer, svensk `README.md`, `LICENSE` och `.github/workflows/` är helt fria från fel och varningar.
2. Kontrollera `git status` och presentera en slutrapport på svenska med skapade entiteter, testtäckning, Hassfest-status och hur komponenten läggs till i Home Assistant på `http://localhost:8123`.
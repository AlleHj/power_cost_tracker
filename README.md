![Version](https://img.shields.io/badge/version-0.2.1-blue.svg)
![Home Assistant](https://img.shields.io/badge/home%20assistant-component-orange.svg)

# Power Cost Tracker

**Power Cost Tracker** är en anpassad hjälparintegration (*helper*) för Home Assistant som i realtid beräknar och summerar både **energiförbrukning (kWh)** och **löpande elkostnad (SEK)** för valfri apparat eller mätpunkt i hemmet.

Genom att kombinera valfritt antal effektsensorer med en dynamisk elprissensor (och eventuellt ett påslag för t.ex. nätavgift och skatt) räknas kostnaden ut löpande över tid och grupperas som en egen enhet i Home Assistant.

---

## Funktioner

- **Enkel installation i gränssnittet:** Konfigureras helt via Home Assistants UI (ingen YAML krävs). Skapa så många instanser du vill, t.ex. en för torktumlaren, en för billaddaren eller en grupp som summerar flera faser/uttag.
- **Lista med valfritt antal effektsensorer (`W` och `kW`):** Välj noll, en eller flera effektsensorer direkt i formuläret. Sensorer med `W` och `kW` kan blandas i samma lista – varje sensor räknas om automatiskt och summeras till en gemensam **Total effekt**-sensor i `kW` som också driver energi- och kostnadsberäkningen. Via **Konfigurera** ser du alltid din befintliga lista och kan lägga till nya sensorer, ta bort enskilda sensorer eller rensa listan helt (tom lista räknas som `0 W` / `0.0 kW`).
- **Byt sensorer eller lägg in historiska startvärden utan att tappa data:** Via **Konfigurera** på en befintlig enhet kan du när som helst uppdatera effektsensorer, elpris eller påslagsentitet samt fylla i **Startvärde energi (kWh)** och **Startvärde kostnad exkl. moms (SEK)** för förbrukning som skett innan mätningen började. Om du fyller i dessa fält efter att mätningen startat adderas värdena direkt ovanpå redan uppmätt energi och kostnad, och **Kostnad (inkl. moms)** räknas automatiskt om utifrån beloppet exkl. moms. Vid **Nollställ** nollställs även startvärdena till `0`.
- **Automatisk enhetsomvandling:**
  - **Effekt:** Stödjer blandade `W`- och `kW`-sensorer (`sensor` med enhetsklass *power*).
  - **Elpris & påslag:** Stödjer både `SEK/kWh` (`kr/kWh`) och `öre/kWh` (t.ex. `sensor` eller `input_number`).
- **Exakt beräkning med 60-sekunderspuls:** Beräknar energi, elkostnad exklusive moms och elkostnad inklusive 25 % moms vid varje ändring av effekt eller pris samt var 60:e sekund när effekten inte är noll. Vid `0 W` pausas onödiga skrivningar för att skona databasen.
- **Stöd för negativa priser och solelexport:** Hanterar både negativa elpriser och negativ effekt utan konstgjorda spärrar.
- **Säker vid omstart och avbrott:** Sparar exakta värden över omstarter (`RestoreSensor`). Om enskilda effektsensorer i listan blir `unavailable`, `unknown` eller ogiltiga ignoreras bara dessa utan att slå ut övriga fungerande sensorer; beräkningen pausas först om alla konfigurerade effektsensorer eller elprisentiteten blir otillgängliga.

---

## Skapade entiteter per enhet

För varje instans skapas en enhet med fem entiteter:

| Entitet | Beskrivning | Enhet |
| :--- | :--- | :--- |
| `sensor.<namn>_kostnad` | Ackumulerad elkostnad exklusive moms sedan senaste nollställning (visas med 2 decimaler). Innehåller attributen `total_price_sek_per_kwh`, `cost_rate_sek_per_hour` och `last_reset`. | `SEK` |
| `sensor.<namn>_kostnad_inkl_moms` | Ackumulerad elkostnad inklusive 25 % moms sedan senaste nollställning (visas med 2 decimaler). Innehåller momsjusterade attributen `total_price_sek_per_kwh`, `cost_rate_sek_per_hour` och `last_reset`. | `SEK` |
| `sensor.<namn>_energi` | Ackumulerad energiförbrukning sedan senaste nollställning (visas med 3 decimaler). Innehåller attributen `power_kw` och `last_reset`. | `kWh` |
| `sensor.<namn>_total_effekt` | Aktuell summerad totaleffekt från alla valda och giltiga effektsensorer i listan (W räknas om till kW automatiskt; visas med 3 decimaler). | `kW` |
| `button.<namn>_nollstall` | Tryckknapp som räknar klart fram till tryckögonblicket och sedan nollställer samtliga tre ackumulerande sensorer. | — |

---

## Installation

### Via HACS (anpassat arkiv)

1. Öppna **HACS** i Home Assistant.
2. Klicka på menyn uppe till höger och välj **Anpassade arkiv** (*Custom repositories*).
3. Lägg till `https://github.com/AlleHj/power_cost_tracker` med kategorin **Integration**.
4. Ladda ner **Power Cost Tracker** och starta om Home Assistant.

### Manuell installation

1. Kopiera mappen `custom_components/power_cost_tracker` till din Home Assistant-konfigurations mapp `config/custom_components/power_cost_tracker`.
2. Starta om Home Assistant.

---

## Kom igång

1. Gå till **Inställningar → Enheter och tjänster → Lägg till integrering**.
2. Sök efter **Power Cost Tracker**.
3. Fyll i fälten:
   - **Namn:** Visningsnamn för enheten (t.ex. `Torktumlare`).
   - **Effektsensorer *(valfri lista)*:** Välj noll, en eller flera effektsensorer (`sensor`, enhetsklass `power`) i `W` eller `kW` – olika enheter summeras automatiskt. Du kan när som helst lägga till eller ta bort sensorer i **Konfigurera**.
   - **Elprisentitet:** Sensor eller `input_number` som visar aktuellt elpris (`SEK/kWh`, `kr/kWh` eller `öre/kWh`).
   - **Påslagsentitet *(valfri)*:** Separat sensor eller `input_number` för nätavgift, elskatt eller påslag. Lämnas tom om inget påslag ska läggas till.

---

## Nollställa via automation (`power_cost_tracker.reset`)

Utöver nollställningsknappen finns tjänsten **`power_cost_tracker.reset`** som kan anropas från automationer och skript – till exempel när tvättmaskinen är klar eller vid månadsskifte.

Du kan rikta åtgärden mot en specifik **entitet**, en **enhet** eller ett helt **område/rum** (*Area*):

```yaml
action: power_cost_tracker.reset
target:
  device_id: <din_enhets_id>
```

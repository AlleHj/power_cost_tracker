![Version](https://img.shields.io/badge/version-0.3.1-blue.svg)
![Home Assistant](https://img.shields.io/badge/home%20assistant-component-orange.svg)

# Power Cost Tracker

**Power Cost Tracker** är en anpassad integration (*Custom Component*) för Home Assistant som i realtid beräknar och summerar **energiförbrukning (kWh)**, **löpande elkostnad (SEK exkl. & inkl. moms)**, **aktuell kostnadstakt (SEK/h inkl. moms)** samt – valfritt per enhet – **enskilda körningar** för exempelvis tvättmaskin, torktumlare, diskmaskin eller billaddare.

Integrationen visas direkt bland dina vanliga integrationer under **Inställningar → Enheter och tjänster → Integreringar** och samlar varje mätpunkt som en egen enhet (*Device*) i Home Assistant.

---

## Funktioner

- **Synlig som vanlig integration i Home Assistant:** Konfigureras helt via gränssnittet (ingen YAML krävs) och visas som ett eget integrationskort under **Enheter och tjänster** precis som övriga custom components. Skapa så många instanser du vill.
- **Lista med valfritt antal effektsensorer (`W` och `kW`):** Välj noll, en eller flera effektsensorer direkt i formuläret. Sensorer med `W` och `kW` blandas fritt och summeras automatiskt till **Total effekt** i `kW`.
- **Realtidssensor för kostnadstakt (`SEK/h` inkl. moms):** Se direkt i grafer eller mätartavlor (*Gauge*) vad apparaten kostar per timme just nu inklusive 25 % moms.
- **Valbar körningsspårare (*Session Tracker*) med start- och avslutsevents:**
  - Slå på körningsspåraren för enheter där du vill mäta enskilda körningar (och låt den vara avstängd för t.ex. värmepump eller huvudmätare).
  - Ställ in **Starttröskel för körning (W)** (när effekten passerar detta värde startar körningen direkt), **Avslutningströskel för körning (W)** och **Väntetid innan körning räknas som klar (minuter)** (när effekten legat på eller under avslutningströskeln under hela väntetiden räknas körningen som avslutad).
  - Skapar automatiskt entiteter som visar om körning pågår, hur länge körningen pågått, hur många `kWh` den drog och exakt vad den kostade **inklusive moms** – värdena räknas live under körningen och ligger sedan kvar tills nästa körning startar.
  - Skickar händelserna `power_cost_tracker_session_started` och `power_cost_tracker_session_finished` på Home Assistants händelsebuss för smidiga pushnotiser och automationer.
- **Historiska startvärden utan dataförlust:** Via **Konfigurera** på en befintlig enhet kan du när som helst uppdatera källentiteter, körningsinställningar samt **Startvärde energi (kWh)** och **Startvärde kostnad exkl. moms (SEK)**. Vid **Nollställ** nollställs totalräknarna och startvärdena till `0`, medan senaste/pågående körning i körningsspåraren lämnas orörd.
- **Automatisk enhetsomvandling & stöd för negativa priser:**
  - **Effekt:** Stödjer `W` och `kW` (inklusive negativ effekt vid solelexport).
  - **Elpris & påslag:** Stödjer `SEK/kWh`, `kr/kWh` och `öre/kWh` (inklusive negativa elpriser).
- **Exakt beräkning & säker vid omstart:** Kombinerar händelsestyrd integrering med en 60-sekunderspuls när effekt förbrukas (och pausar onödiga databasskrivningar vid `0 W` när ingen körning pågår). Samtliga totalräknare och körningsentiteter sparas över omstarter (`RestoreSensor` / `RestoreEntity`).

---

## Skapade entiteter per enhet

### Basentiteter (skapas alltid – 6 st)

| Entitet | Beskrivning | Enhet |
| :--- | :--- | :--- |
| `sensor.<namn>_kostnad` | Ackumulerad elkostnad exklusive moms sedan senaste nollställning (2 decimaler). Attribut: `total_price_sek_per_kwh`, `cost_rate_sek_per_hour`, `last_reset`. | `SEK` |
| `sensor.<namn>_kostnad_inkl_moms` | Ackumulerad elkostnad inklusive 25 % moms sedan senaste nollställning (2 decimaler). Attribut: momsjusterade `total_price_sek_per_kwh`, `cost_rate_sek_per_hour`, `last_reset`. | `SEK` |
| `sensor.<namn>_kostnadstakt_inkl_moms` | Aktuell kostnadstakt inklusive 25 % moms i realtid (2 decimaler). Attribut: `cost_rate_sek_per_hour` (exkl. moms), `total_price_incl_vat_sek_per_kwh`, `power_kw`. | `SEK/h` |
| `sensor.<namn>_energi` | Ackumulerad energiförbrukning sedan senaste nollställning (3 decimaler). Attribut: `power_kw`, `last_reset`. | `kWh` |
| `sensor.<namn>_total_effekt` | Aktuell summerad totaleffekt från alla valda och giltiga effektsensorer (3 decimaler). | `kW` |
| `button.<namn>_nollstall` | Tryckknapp som räknar klart fram till tryckögonblicket och nollställer totalräknarna (`Kostnad`, `Kostnad (inkl. moms)` och `Energi`). | — |

### Körningsentiteter (skapas när *Aktivera körningsspårare* är påslaget – 4 st)

Körningssensorerna nollställs automatiskt när en **ny** körning startar, uppdateras live under körningen (inklusive under vänteminuterna) och behåller sina slutvärden efter avslut tills nästa körning startar:

| Entitet | Beskrivning | Enhet |
| :--- | :--- | :--- |
| `binary_sensor.<namn>_korning_aktiv` | Visar `on` medan en körning pågår och `off` när den är klar. Attribut: `session_start_threshold_w`, `session_stop_threshold_w`, `session_finish_delay_minutes`, `waiting_for_finish`, `session_started_at`, `session_finished_at`. | — |
| `sensor.<namn>_korningstid` | Hur länge pågående eller senaste körning har pågått (visas som `HH:MM:SS` i Home Assistant). Attribut: `duration_minutes`, `session_active`, `session_started_at`, `session_finished_at`, `last_reset`. | `s` |
| `sensor.<namn>_korning_energi` | Energiförbrukning för pågående eller senaste körning (3 decimaler). Attribut: `session_active`, `session_started_at`, `session_finished_at`, `last_reset`. | `kWh` |
| `sensor.<namn>_korning_kostnad_inkl_moms` | Exakt elkostnad inklusive 25 % moms för pågående eller senaste körning (2 decimaler). Attribut: `session_cost_excl_vat_sek`, `session_active`, `session_started_at`, `session_finished_at`, `last_reset`. | `SEK` |

> Om du senare avaktiverar **Aktivera körningsspårare** via **Konfigurera** rensas de fyra körningsentiteterna automatiskt bort från enheten.

---

## Installation

### Via HACS (anpassat arkiv)

1. Öppna **HACS** i Home Assistant.
2. Klicka på menyn uppe till höger och välj **Anpassade arkiv** (*Custom repositories*).
3. Lägg till `https://github.com/AlleHj/power_cost_tracker` med kategorin **Integration**.
4. Ladda ner **Power Cost Tracker** och starta om Home Assistant.

### Manuell installation

1. Kopiera mappen `custom_components/power_cost_tracker` till `config/custom_components/power_cost_tracker`.
2. Starta om Home Assistant.

---

## Kom igång

1. Gå till **Inställningar → Enheter och tjänster → Lägg till integrering**.
2. Sök efter **Power Cost Tracker**.
3. Fyll i inställningarna:
   - **Namn:** Visningsnamn för enheten (t.ex. `Tvättmaskin` eller `Värmepump`).
   - **Effektsensorer *(valfri lista)*:** Välj noll, en eller flera effektsensorer (`sensor`, enhetsklass `power`) i `W` eller `kW`.
   - **Elprissensor:** Sensor eller `input_number` med aktuellt elpris (`SEK/kWh`, `kr/kWh` eller `öre/kWh`).
   - **Påslagssensor *(valfri)*:** Sensor eller `input_number` för nätavgift, elskatt eller påslag per `kWh`.
   - **Aktivera körningsspårare *(valfri)*:** Slå på för apparater med tydliga körningar.
   - **Starttröskel för körning (W):** När effekten passerar detta värde startar körningen **direkt** utan tidsfördröjning (standard `10 W`).
   - **Avslutningströskel för körning (W):** När effekten sjunker till eller under detta värde under väntetiden räknas körningen som klar (standard `5 W`; får inte vara högre än starttröskeln).
   - **Väntetid innan körning räknas som klar (minuter):** Hur många minuter effekten ska ligga på eller under avslutningströskeln i sträck för att körningen ska räknas som avslutad (standard `3 min`).

---

## Händelser (Events) & Automationsexempel

När körningsspåraren är aktiverad skickas två händelser på Home Assistants händelsebuss:

1. **`power_cost_tracker_session_started`** – skickas direkt när effekten passerar starttröskeln:
   - `entry_id`, `device_id`, `name`, `started_at`, `power_w`, `start_threshold_w`, `stop_threshold_w`
2. **`power_cost_tracker_session_finished`** – skickas när effekten legat på eller under avslutningströskeln under hela väntetiden:
   - `entry_id`, `device_id`, `name`, `started_at`, `finished_at`, `duration_seconds`, `duration_minutes`, `energy_kwh`, `cost_sek` (exkl. moms), `cost_incl_vat_sek` (inkl. 25 % moms)

### Exempel: Pushnotis när tvättmaskinen startar och är klar

```yaml
automation:
  - alias: "Notis när tvättmaskinen startar"
    triggers:
      - trigger: event
        event_type: power_cost_tracker_session_started
        event_data:
          name: "Tvättmaskin"
    actions:
      - action: notify.mobile_app_min_telefon
        data:
          title: "Tvättmaskinen har startat"
          message: "Aktuell effekt vid start: {{ trigger.event.data.power_w | round(0) }} W."

  - alias: "Notis med kostnad när tvättmaskinen är klar"
    triggers:
      - trigger: event
        event_type: power_cost_tracker_session_finished
        event_data:
          name: "Tvättmaskin"
    actions:
      - action: notify.mobile_app_min_telefon
        data:
          title: "Tvättmaskinen är klar!"
          message: >-
            Tid: {{ trigger.event.data.duration_minutes | round(0) }} min |
            Förbrukning: {{ trigger.event.data.energy_kwh | round(2) }} kWh |
            Kostnad inkl. moms: {{ trigger.event.data.cost_incl_vat_sek | round(2) }} kr.
```

---

## Nollställa totalräknarna via automation (`power_cost_tracker.reset`)

Utöver nollställningsknappen finns tjänsten **`power_cost_tracker.reset`** (t.ex. vid månadsskifte). Den nollställer totalräknarna (`Kostnad`, `Kostnad (inkl. moms)` och `Energi`), medan senaste/pågående körning i körningsspåraren lämnas orörd:

```yaml
action: power_cost_tracker.reset
target:
  device_id: <din_enhets_id>
```

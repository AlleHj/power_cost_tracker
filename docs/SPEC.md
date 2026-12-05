# Version: 2026-12-05 - Komplett teknisk specifikation för Power Cost Tracker

# Projektspecifikation: Power Cost Tracker (`power_cost_tracker`)

## 1. Projektöversikt och Syfte
Power Cost Tracker är en skräddarsydd integration (Custom Component av typen `helper`) för Home Assistant. Syftet med komponenten är att i realtid beräkna och ackumulerera både den faktiska energiförbrukningen ($\text{kWh}$) och den löpande elkostnaden ($\text{SEK}$) för valfri elektrisk förbrukare eller mätpunkt i hemmet.

Komponenten kombinerar en realtidssensor för effekt med dynamiska prissensorer (spotpris samt en valfri påslagsentitet) och integrerar kostnaden över tid. Varje skapad instans grupperas snyggt som en sammanhållen enhet (`Device`) i Home Assistant och kan nollställas manuellt via en knapp i gränssnittet eller programmatiskt via en action i automationer.

- **Domännamn:** `power_cost_tracker`
- **Plattformar:** `[Platform.SENSOR, Platform.BUTTON]`
- **Integrationstyp:** `helper` (`"integration_type": "helper"` i `manifest.json`)
- **IoT-klass:** `calculated` (`"iot_class": "calculated"` i `manifest.json`)
- **Runtime-data & typning:** `type PowerCostTrackerConfigEntry = ConfigEntry[PowerCostTrackerCoordinator]` via `entry.runtime_data` (inga otypade uppslagsverk i `hass.data[DOMAIN]`).

---

## 2. Filstruktur

Komponenten placeras under `custom_components/power_cost_tracker/` med en tydlig uppdelning av ansvar:

- `custom_components/power_cost_tracker/manifest.json` – Metadata för integrationen (`domain: "power_cost_tracker"`, `config_flow: true`, `integration_type: "helper"`, `iot_class: "calculated"`, `dependencies: []`, `requirements: []`).
- `custom_components/power_cost_tracker/const.py` – Domännamn, plattformslista, konfigurationsnycklar, heartbeat-intervall (`60` s), momsfaktor (`1.25`), tjänstnamn och övriga standardvärden.
- `custom_components/power_cost_tracker/__init__.py` – `async_setup`, `async_setup_entry`, `async_unload_entry`, `PowerCostTrackerConfigEntry`, uppstart och nedstängning av coordinator, registrering via `entry.async_on_unload` samt registrering av action-anropet `power_cost_tracker.reset`.
- `custom_components/power_cost_tracker/coordinator.py` – Central beräkningsmotor (`PowerCostTrackerCoordinator`) som håller samman lyssnare för effekt-, elpris- och påslagsentiteterna (`async_track_state_change_event`), hanterar 60-sekunderspulsen (`async_track_time_interval`), utför vänster Riemann-integrering, sköter paus/återupptagning vid `unavailable`/`unknown` samt synkroniserar nollställning mellan kostnads- och energisensorn.
- `custom_components/power_cost_tracker/config_flow.py` – Hanterar användargränssnittet för både nyinstallation (`ConfigFlow`) och redigering (`OptionsFlow`) med moderna väljare (`EntitySelector`) och validering.
- `custom_components/power_cost_tracker/sensor.py` – Definierar kostnadssensorn exklusive moms (`SEK`), kostnadssensorn inklusive 25 % moms (`SEK`) och energisensorn (`kWh`), hanterar återställning efter omstart (`RestoreSensor`), `DeviceInfo`, `last_reset` samt exponerar extra attribut.
- `custom_components/power_cost_tracker/button.py` – Definierar nollställningsknappen (`ButtonEntity`) och kopplar den till enhetens gemensamma nollställningsmetod.
- `custom_components/power_cost_tracker/services.yaml` – Beskriver tjänsten `reset` med `target` för `device`, `entity` och `area` så att den dyker upp med tydliga texter och väljare i Home Assistants automationsredigerare.
- `custom_components/power_cost_tracker/strings.json` – Källsträngar för `config`, `options`, `entity` och `services`.
- `custom_components/power_cost_tracker/translations/sv.json` – Fullständig svensk översättning (speglar `strings.json`).
- `custom_components/power_cost_tracker/translations/en.json` – Fullständig engelsk översättning (speglar `strings.json`).

---

## 3. Funktionella Krav och Konfiguration (`ConfigFlow` & `OptionsFlow`)

All konfiguration sker helt via Home Assistants användargränssnitt (Inställningar → Enheter och tjänster → Lägg till integrering), utan krav på YAML-konfiguration. Användaren kan skapa ett obegränsat antal instanser för olika apparater. Varje instans identifieras stabilt av `entry.entry_id`.

### 3.1 Konfigurationsnycklar (`const.py`)
- `DOMAIN = "power_cost_tracker"`
- `CONF_NAME = "name"` (från `homeassistant.const.CONF_NAME`)
- `CONF_POWER_ENTITY = "power_entity"`
- `CONF_PRICE_ENTITY = "price_entity"`
- `CONF_SURCHARGE_ENTITY = "surcharge_entity"`
- `CONF_INITIAL_ENERGY_KWH = "initial_energy_kwh"`
- `CONF_INITIAL_COST_SEK = "initial_cost_sek"`
- `HEARTBEAT_INTERVAL_SECONDS = 60`
- `VAT_MULTIPLIER = 1.25`
- `SERVICE_RESET = "reset"`

### 3.2 `ConfigFlow` (`async_step_user`)
| Fält / Nyckel | Obligatorisk | Selektor / Typ | Beskrivning |
| :--- | :--- | :--- | :--- |
| `name` (`CONF_NAME`) | Ja | `TextSelector()` (icke-tom efter `.strip()`) | Visningsnamn för mätpunkten (t.ex. `Torktumlare` eller `Billaddare`). Styr `ConfigEntry.title` och `DeviceInfo.name`. |
| `power_entity` (`CONF_POWER_ENTITY`) | Ja | `EntitySelector(EntitySelectorConfig(domain=["sensor", "input_number"]))` | Källentitet som rapporterar aktuell effekt i `W` eller `kW`. |
| `price_entity` (`CONF_PRICE_ENTITY`) | Ja | `EntitySelector(EntitySelectorConfig(domain=["sensor", "input_number"]))` | Källentitet som rapporterar aktuellt elpris i realtid (`SEK/kWh`, `kr/kWh`, `öre/kWh` m.fl.). |
| `surcharge_entity` (`CONF_SURCHARGE_ENTITY`) | Nej | `EntitySelector(EntitySelectorConfig(domain=["sensor", "input_number"]))` | Valfri källentitet för påslag, elöverföring, skatter eller liknande rörliga avgifter per `kWh`. Om fältet lämnas tomt beräknas kostnaden enbart på elprisentiteten (`0.0 SEK/kWh` påslag). |

### 3.3 `OptionsFlow` (`async_step_init`)
Via **Konfigurera**-knappen på en befintlig instans kan användaren när som helst byta ut källentiteterna för effekt, elpris eller påslag samt ange/justera historiska startvärden **utan** att förlora sin ackumulerade historik eller nollställa räknarna:
- Schemafält:
  - `power_entity` (Obligatorisk, `EntitySelector` för `["sensor", "input_number"]`)
  - `price_entity` (Obligatorisk, `EntitySelector` för `["sensor", "input_number"]`)
  - `surcharge_entity` (Valfri, `EntitySelector` för `["sensor", "input_number"]`; kan lämnas tom/rensas för att ta bort påslagsentitet)
  - `initial_energy_kwh` (Valfri, `NumberSelector` med `min=0.0`, `step="any"`, `unit_of_measurement="kWh"`, `mode=NumberSelectorMode.BOX`, standardvärde `0.0`) – historisk energiförbrukning innan mätningen påbörjades (eller som ska läggas till i efterhand).
  - `initial_cost_sek` (Valfri, `NumberSelector` med `min=0.0`, `step="any"`, `unit_of_measurement="SEK"`, `mode=NumberSelectorMode.BOX`, standardvärde `0.0`) – historisk elkostnad **exklusive moms** innan mätningen påbörjades (sensorn inkl. 25 % moms räknar ut sitt belopp från totalbeloppet exkl. moms).
- Nuvarande värden hämtas från `entry.options` med fallback till `entry.data` (och `0.0` som standardvärde för startvärdesfälten) och förifylls via `suggested_value`.
- Vid giltig inlämning sparas konfigurationen i `entry.options`. Före omladdning i `_async_update_listener` beräknas mellanskillnaden (`nytt_startvärde - tidigare_startvärde`) och adderas direkt till `total_energy_kwh` och `total_cost_sek`, så att:
  - Om användaren fyller i fälten **efter** att mätning redan påbörjats adderas startvärdena ovanpå redan uppmätt energi och kostnad.
  - Om användaren senare öppnar `OptionsFlow` för att ändra källsensorer utan att ändra startvärdena sker ingen dubbelräkning.
- Eftersom sensorernas `unique_id` baseras på `entry.entry_id` och tillstånd sparas via `RestoreSensor`, återställs exakta ackumulerade värden (inklusive startvärdena) och `last_reset` sömlöst vid omladdningen.

### 3.4 Valideringsregler och Felnycklar (`errors`)
Validering körs vid inlämning i både `ConfigFlow` och `OptionsFlow`:
1. **Namn (`name`, endast `ConfigFlow`):** Efter `.strip()` måste strängen ha längd `>= 1`. Annars sätts felnyckel `errors[CONF_NAME] = "invalid_name"`.
2. **Källentiteters existens:** För `power_entity`, `price_entity` samt `surcharge_entity` (om angiven och icke-tom) kontrolleras `state = hass.states.get(entity_id)`. Om `state is None` sätts felnyckel på respektive fält: `"entity_not_found"`.
3. **Källentiteters domän:** Entitetens domän (`entity_id.split(".", 1)[0]`) måste vara `"sensor"` eller `"input_number"`. Annars sätts felnyckel på respektive fält: `"invalid_entity_domain"`.
4. **Tillfälligt `unavailable`/`unknown` vid konfiguration:** En befintlig entitet i `hass.states` vars tillstånd för stunden är `unavailable` eller `unknown` ska **accepteras** vid konfiguration (hanteras defensivt i drift).
5. **Startvärden (`initial_energy_kwh`, `initial_cost_sek` i `OptionsFlow`):** Tomt fält (`None` eller `""`) tolkas som `0.0`. Annars måste värdet vara ett finit tal `>= 0.0`; vid ogiltigt eller negativt värde sätts felnyckel `errors[field] = "invalid_initial_value"`.

---

## 4. Enhets- och Entitetsarkitektur

Varje konfigurerad instans skapar exakt en virtuell enhet (`Device`) under domänen `power_cost_tracker` med:
- `identifiers = {(DOMAIN, entry.entry_id)}`
- `name = entry.title`
- `manufacturer = "Power Cost Tracker"`
- `model = "Virtual Energy & Cost Meter"`
- `entry_type = DeviceEntryType.SERVICE`

Samtliga entiteter sätter `_attr_has_entity_name = True` och kopplas till ovanstående `DeviceInfo`.

### 4.1 Entitetstabell

| Entitet (svenskt standard-ID) | Plattform | `translation_key` | `unique_id`-mönster | `device_class` | `state_class` | `native_unit_of_measurement` | `suggested_display_precision` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `sensor.<namn>_kostnad` | `Platform.SENSOR` | `"cost"` | `f"{entry.entry_id}_cost"` | `SensorDeviceClass.MONETARY` | `SensorStateClass.TOTAL` | `"SEK"` | `2` |
| `sensor.<namn>_kostnad_inkl_moms` | `Platform.SENSOR` | `"cost_incl_vat"` | `f"{entry.entry_id}_cost_incl_vat"` | `SensorDeviceClass.MONETARY` | `SensorStateClass.TOTAL` | `"SEK"` | `2` |
| `sensor.<namn>_energi` | `Platform.SENSOR` | `"energy"` | `f"{entry.entry_id}_energy"` | `SensorDeviceClass.ENERGY` | `SensorStateClass.TOTAL` | `UnitOfEnergy.KILO_WATT_HOUR` (`"kWh"`) | `3` |
| `button.<namn>_nollstall` | `Platform.BUTTON` | `"reset"` | `f"{entry.entry_id}_reset"` | `None` | — | — | — |

Översättningar i `strings.json` och `translations/`:
- `sv.json`: `cost` → `"Kostnad"`, `cost_incl_vat` → `"Kostnad (inkl. moms)"`, `energy` → `"Energi"`, `reset` → `"Nollställ"`.
- `en.json` & `strings.json`: `cost` → `"Cost"`, `cost_incl_vat` → `"Cost (incl. VAT)"`, `energy` → `"Energy"`, `reset` → `"Reset"`.

### 4.2 Extra tillståndsattribut och `last_reset`
Samtliga tre sensorer använder `SensorStateClass.TOTAL` (valt framför `total_increasing` eftersom både kostnad och energi tillåts minska vid negativa elpriser eller solelexport) och exponerar:
- `SensorEntity.last_reset: datetime | None` (UTC-tidsstämpel för senaste nollställning, eller skapandetidpunkt vid första start).
- `extra_state_attributes`:
  - **Kostnadssensor exkl. moms (`cost`):**
    - `"total_price_sek_per_kwh"`: `float | None` – aktuellt sammanlagt timpris exkl. moms (`elpris + påslag` i `SEK/kWh`), eller `None` om pris/påslag är ogiltigt.
    - `"cost_rate_sek_per_hour"`: `float | None` – aktuell kostnadstakt exkl. moms (`P_kW * C_totalt_pris` i `SEK/h`), eller `None` om nödvändig källsensor är ogiltig.
    - `"last_reset"`: `str` – ISO 8601 UTC-sträng av `last_reset`.
  - **Kostnadssensor inkl. 25 % moms (`cost_incl_vat`):**
    - `native_value`: `total_cost_sek * 1.25` (beräknas defensivt via `math.isfinite`; returnerar `None` om basvärdet är `None` eller icke-finit).
    - `"total_price_sek_per_kwh"`: `float | None` – aktuellt sammanlagt timpris inkl. 25 % moms (`total_price * 1.25` i `SEK/kWh`), eller `None` om pris/påslag är ogiltigt.
    - `"cost_rate_sek_per_hour"`: `float | None` – aktuell kostnadstakt inkl. 25 % moms (`cost_rate * 1.25` i `SEK/h`), eller `None` om nödvändig källsensor är ogiltig.
    - `"last_reset"`: `str` – ISO 8601 UTC-sträng av `last_reset`.
  - **Energisensor (`energy`):**
    - `"power_kw"`: `float | None` – aktuell inläst effekt normaliserad till `kW`, eller `None` om effektsensorn är ogiltig.
    - `"last_reset"`: `str` – ISO 8601 UTC-sträng av `last_reset`.

> **Precision:** `native_value` returnerar det fulla interna flyttalet (`float`) utan avrundning i beräkningsmotorn för att undvika ackumulerade avrundningsfel över tid. Presentationen i gränssnittet styrs via `suggested_display_precision` (`2` decimaler för kostnadssensorerna, `3` decimaler för energi).

### 4.3 Nollställningsknapp (`button.<namn>_nollstall`)
En dedikerad tryckknapp som omedelbart nollställer kostnadssensorn exkl. moms (`0.00 SEK`), kostnadssensorn inkl. moms (`0.00 SEK`) och energisensorn (`0.000 kWh`) för den specifika enheten, **samt nollställer inställningsfälten `initial_energy_kwh` och `initial_cost_sek` till `0.0`** i `entry.options`. När knappen trycks in utförs en sista delberäkning fram till exakt tryckögonblick, därefter sätts de ackumulerade värdena och startvärdena till noll och tidsstämpeln `last_reset` uppdateras till aktuell UTC-tid på samtliga sensorer.

---

## 5. Tjänster / Actions för Automation

Utöver knappen registrerar integrationen domäntjänsten `power_cost_tracker.reset` i `async_setup` (och beskriver den i `services.yaml`):
- **Tjänstenamn:** `power_cost_tracker.reset`
- **Målstyrning (`Target` i `services.yaml`):** Kan riktas mot en enskild enhet (`device`, integration `power_cost_tracker`), specifika sensorer/knappar (`entity`, integration `power_cost_tracker`, domän `["sensor", "button"]`) eller en hel yta/rum (`area`).
- **Beteende vid anrop:**
  1. Löser ut alla berörda `ConfigEntry`-instanser tillhörande domänen `power_cost_tracker` från angivna `device_id`, `entity_id` och/eller `area_id` (deduplicerat så varje instans nollställs exakt en gång per anrop).
  2. För varje träffad instans anropas samma metod som nollställningsknappen (`coordinator.async_reset()`):
     - Utför en sista delberäkning fram till exakt anropstidpunkt (`now = dt_util.utcnow()`).
     - Sätter ackumulerad kostnad till `0.0` (`SEK`) och ackumulerad energi till `0.0` (`kWh`).
     - Nollställer `initial_energy_kwh` och `initial_cost_sek` till `0.0` i både koordinatorn och `entry.options` (utan onödig omladdning av entiteterna).
     - Uppdaterar `last_reset = now` och `last_update = now`.
     - Skriver omedelbart nya tillstånd till samtliga tre sensorer (`async_write_ha_state()`).

---

## 6. Matematisk Modell och Beräkningsmotor

För att garantera hög exakthet – även för laster som ligger helt konstant under lång tid utan att skicka nya mätvärden – kombinerar komponenten händelsestyrd beräkning med en tidsstyrd puls (heartbeat). Alla tidsstämplar använder UTC (`dt_util.utcnow()`).

### 6.1 Tidsintegrering (Vänster Riemann-summa)
Beräkningsmotorn (`PowerCostTrackerCoordinator`) håller hela tiden reda på:
- `last_valid_power_kw: float | None`
- `last_valid_total_price: float | None`
- `last_update: datetime | None`
- `total_energy_kwh: float`
- `total_cost_sek: float`
- `last_reset: datetime`

Så fort någon av de konfigurerade källentiteterna ändrar värde (`async_track_state_change_event`) – eller när den interna timern slår till – beräknas tidsdifferensen i sekunder:
$$\Delta t = (t_{\text{nu}} - t_{\text{föregående}}).\text{total\_seconds}()$$

Om föregående tillstånd var giltigt (`last_valid_power_kw is not None` och `last_valid_total_price is not None` och `last_update is not None`) samt $\Delta t > 0$:
$$\Delta E_{\text{kWh}} = P_{\text{föregående (kW)}} \times \frac{\Delta t}{3600}$$
$$C_{\text{totalt pris}} = C_{\text{elpris (SEK/kWh)}} + C_{\text{påslag (SEK/kWh)}}$$
$$\Delta \text{Kostnad}_{\text{SEK}} = \Delta E_{\text{kWh}} \times C_{\text{föregående totalt pris}}$$

Därefter adderas $\Delta E_{\text{kWh}}$ och $\Delta \text{Kostnad}_{\text{SEK}}$ till de ackumulerade totalvärdena, och $t_{\text{föregående}}$ flyttas fram till $t_{\text{nu}}$ med aktuella nyinlästa och normaliserade värden.

### 6.2 Tidsstyrd uppdatering (Heartbeat) och Databasoptimering
- En intern timer (`async_track_time_interval(..., timedelta(seconds=60))`) registreras med `entry.async_on_unload(...)`.
- **När $P \neq 0$ och källsensorerna är giltiga:** Var 60:e sekund utförs integreringen för de senaste 60 sekunderna och båda sensorerna uppdaterar sitt tillstånd i Home Assistant (`async_write_ha_state()`).
- **När $P = 0\text{ W}$:**
  - Vid övergången till `0 W` integreras intervallet fram till övergångsögonblicket med föregående effekt, och sensorerna skrivs **en gång** så att slutvärden samt `power_kw = 0.0` och `cost_rate_sek_per_hour = 0.0` registreras.
  - Så länge effekten förblir exakt `0.0 W` pausas efterföljande skrivningar av oförändrade värden till Home Assistants tillståndsmaskin (exempelvis vid heartbeat), vilket förhindrar onödig belastning och tillväxt i Home Assistants databas (Recorder).

### 6.3 Automatisk Enhetsnormalisering
Komponenten avläser dynamiskt attributet `unit_of_measurement` från respektive källentitet vid varje inläsning:
- **Effekt (`power_entity`):**
  - Om enheten är `"W"` (skiftlägesokänsligt, `.lower() == "w"`): `värde / 1000.0` → `kW`.
  - Om enheten är `"kW"` (skiftlägesokänsligt, `.lower() == "kw"`): `värde` → `kW`.
  - Saknad enhet (`None` eller `""`): tolkas som `W` (`värde / 1000.0`).
  - Annan okänd enhet (t.ex. `"A"`): logga varning och betrakta mätvärdet som ogiltigt (pausa integrering).
- **Elpris & Påslag (`price_entity`, `surcharge_entity`):**
  - Om enheten (`.lower()`) innehåller `"öre"`, `"ore"` eller `"c/"` (t.ex. `öre/kWh`, `ore/kWh`, `c/kWh`): `värde / 100.0` → `SEK/kWh`.
  - Om enheten är `"SEK/kWh"`, `"kr/kWh"` eller saknar enhet/prefix (t.ex. en ren siffra i en `input_number` angiven i kronor): tolkas värdet som `SEK/kWh`.
- **Påslag utan entitet:** Om `surcharge_entity` inte är konfigurerad är påslaget `0.0 SEK/kWh`.

### 6.4 Hantering av Negativa Värden
Komponenten tillämpar inga konstgjorda nollspärrar:
- **Negativt elpris:** Om det sammanlagda priset ($C_{\text{totalt pris}}$) är negativt medan en apparat förbrukar positiv effekt kommer $\Delta \text{Kostnad}_{\text{SEK}}$ att bli negativ, varpå den ackumulerade kostnaden sjunker precis som i verkligheten.
- **Negativ effekt:** Om effektentiteten rapporterar negativ effekt (exempelvis vid mätning på en huvudmätare under solelexport) minskar både energimängden och kostnaden proportionerligt (vid positivt totalpris).

---

## 7. Tillståndshantering, Persistens och Kantfall

### 7.1 Överlevnad vid omstart (`RestoreSensor`)
- Samtliga tre sensorer (`cost`, `cost_incl_vat` och `energy`) ärver `RestoreSensor` och `SensorEntity` och sparar sitt exakta interna tillstånd (inklusive full oavrundad decimalprecision och `last_reset`-tidsstämpel).
- I `async_added_to_hass()` anropas `await self.async_get_last_sensor_data()` och `await self.async_get_last_state()`:
  - Om giltigt sparat numeriskt `native_value` finns återställs full flyttalsprecision in i coordinatorn (`total_cost_sek` respektive `total_energy_kwh`).
  - För `cost_incl_vat`: om bas-kostnadssensorn (`cost`) redan återställts beräknas värdet direkt som `total_cost_sek * 1.25`; om bas-kostnadssensorn saknar sparat värde men `cost_incl_vat` har ett giltigt sparat värde återställs bas-kostnaden som `restored_value / 1.25` (samt `last_reset` om den saknas).
  - Om `last_reset` finns i det återställda tillståndets attribut parsas det via `dt_util.parse_datetime` (annars behålls/sätts nuvarande UTC-tid).
- När komponenten startar (eller efter återställning) genomför coordinatorn en initial synkron avläsning av nuvarande källsensorer utan att räkna energi för tiden Home Assistant var avstängd.

### 7.2 Long-Term Statistics (LTS)
Eftersom sensorerna är konfigurerade med korrekta enheter (`SEK`, `kWh`), `device_class` (`monetary`, `energy`), `state_class: total` samt uppdaterar `last_reset` vid varje nollställning, är de fullt kompatibla med Home Assistants långtidsstatistik.

### 7.3 Otillgängliga eller icke-numeriska källsensorer (`unavailable` / `unknown`)
- Tillstånden `STATE_UNAVAILABLE`, `STATE_UNKNOWN`, `None`, tom sträng samt icke-numeriska strängar eller icke-finita tal (`"NaN"`, `"inf"`, `"abc"`) hanteras defensivt via `math.isfinite` före/vid `float()`-konvertering.
- Om `power_entity`, `price_entity` eller **konfigurerad** `surcharge_entity` tillfälligt tappar kontakten och blir `unavailable`, `unknown` eller icke-numerisk:
  1. Komponenten beräknar klart intervallet fram till det ögonblick sensorn försvann med de senast kända giltiga värdena.
  2. Därefter pausas vidare integrering (`last_valid_power_kw = None` / `last_valid_total_price = None`, `last_update = now`).
  3. Sensorerna behåller sina senast ackumulerade totalvärden i tillståndsmaskinen, medan aktuella takter/attribut (`power_kw`, `total_price_sek_per_kwh`, `cost_rate_sek_per_hour`) sätts till `None`.
  4. Så snart samtliga konfigurerade källsensorer rapporterar giltiga finita numeriska värden igen återupptas tidsstämplingen från återkomstögonblicket (`last_update = now`) utan att skapa felaktiga hopp för tiden de var nere.

### 7.4 Livscykel och städning
- All kod ska vara 100 % asynkron och fri från blockerande I/O i händelseloopen.
- Tillståndslyssnare (`async_track_state_change_event`) använder `@callback`.
- Samtliga lyssnare och timers registreras med `entry.async_on_unload(...)` så att omladdning och borttagning (`async_unload_entry`) städar upp utan minnesläckor.

---

## 8. Acceptanskriterier (AC)

Varje acceptanskriterium ska verifieras maskinellt av `tester`:

- **AC-1 (Metadata & Översättningar):** `manifest.json` innehåller `domain: "power_cost_tracker"`, `config_flow: true`, `integration_type: "helper"` och `iot_class: "calculated"`. `strings.json`, `translations/sv.json` och `translations/en.json` existerar med fullständiga nycklar för `config`, `options`, `entity` och `services`.
- **AC-2 (`ConfigFlow` & Validering):** Användaren kan skapa obegränsat antal instanser via UI med obligatoriskt `name`, `power_entity` och `price_entity` samt valfritt `surcharge_entity` (selektorer för `sensor` och `input_number`). Tomt namn ger `invalid_name`, saknad entitet ger `entity_not_found`, fel domän ger `invalid_entity_domain`. Temporärt `unavailable` befintlig entitet accepteras.
- **AC-3 (`OptionsFlow`):** Användaren kan via `OptionsFlow` ändra `power_entity`, `price_entity` och `surcharge_entity` (inklusive rensa valfri `surcharge_entity`). Ackumulerad kostnad, ackumulerad energi och `last_reset` bevaras oförändrade över omladdningen.
- **AC-4 (Enhet & Entitetsmetadata):** Varje instans skapar en `Device` (`identifiers={(DOMAIN, entry.entry_id)}`) med exakt fyra entiteter: `cost`-sensor (`monetary`, `total`, `SEK`, precision `2`, `unique_id="{entry_id}_cost"`), `cost_incl_vat`-sensor (`monetary`, `total`, `SEK`, precision `2`, `unique_id="{entry_id}_cost_incl_vat"`), `energy`-sensor (`energy`, `total`, `kWh`, precision `3`, `unique_id="{entry_id}_energy"`) samt `reset`-knapp (`unique_id="{entry_id}_reset"`), alla med `_attr_has_entity_name = True`.
- **AC-5 (Vänster Riemann-integrering & Precision):** Vid ändring av effekt, elpris eller påslag beräknas $\Delta E = P_{\text{föregående}} \cdot \Delta t / 3600$ och $\Delta \text{Kostnad} = \Delta E \cdot (C_{\text{elpris}} + C_{\text{påslag}})$ med full intern flyttalsprecision (`float`).
- **AC-6 (Heartbeat & 0 W-optimering):** När $P \neq 0$ uppdaterar en 60-sekunderspuls energi och kostnad löpande. När effekt övergår till `0 W` beräknas sista delintervallet, sensorerna skrivs med `0.0 kW` / `0.0 SEK/h`, och därefter pausas oförändrade tillståndsskrivningar så länge effekten förblir `0 W`.
- **AC-7 (Enhetsnormalisering):** Effekt i `W` delas med `1000`, `kW` behålls oförändrad. Pris och påslag med `öre`/`ore`/`c/` i enheten delas med `100`, medan `SEK/kWh`, `kr/kWh` eller enhetslös entitet tolkas som `SEK/kWh`.
- **AC-8 (Negativa värden):** Negativt totalpris vid positiv effekt minskar ackumulerad kostnad (både exkl. och inkl. moms). Negativ effekt minskar både ackumulerad energi och kostnad proportionerligt.
- **AC-9 (Attribut & `last_reset`):** Kostnadssensorn (`cost`) exponerar `total_price_sek_per_kwh`, `cost_rate_sek_per_hour` och `last_reset` (samt `SensorEntity.last_reset`). Kostnadssensorn inkl. moms (`cost_incl_vat`) exponerar momsjusterade `total_price_sek_per_kwh` (`* 1.25`), `cost_rate_sek_per_hour` (`* 1.25`) och `last_reset`. Energisensorn (`energy`) exponerar `power_kw` och `last_reset` (samt `SensorEntity.last_reset`).
- **AC-10 (Nollställningsknapp):** Tryck på `button.<namn>_nollstall` utför en sista delberäkning fram till tryckögonblicket, sätter samtliga tre sensorer (`cost`, `cost_incl_vat`, `energy`) till `0.0` och uppdaterar `last_reset` till aktuell UTC-tid på samtliga sensorer.
- **AC-11 (Tjänst `power_cost_tracker.reset`):** Tjänsten kan riktas mot `device`, `entity` eller `area`, utför sista delberäkning för berörda instanser och nollställer kostnad (exkl. och inkl. moms) och energi samt uppdaterar `last_reset` utan dubblettanrop.
- **AC-12 (Otillgängliga & ogiltiga källsensorer):** Om `power_entity`, `price_entity` eller konfigurerad `surcharge_entity` blir `unavailable`, `unknown` eller icke-numerisk (`"abc"`, `"NaN"`), slutförs intervallet fram till avbrottet, vidare integrering pausas utan felaktigt hopp under nedtiden, ackumulerade värden behålls och integreringen återupptas när alla konfigurerade källor åter är giltiga.
- **AC-13 (Omstart & `RestoreSensor`):** Vid omladdning/omstart återställs exakta oavrundade flyttalsvärden för kostnad (exkl. och inkl. moms) och energi samt `last_reset` via `RestoreSensor` utan att räkna tid medan Home Assistant var nere.
- **AC-14 (Kodstandard, Typning, CI & Deprecations):** Integrationen använder `entry.runtime_data` med `PowerCostTrackerConfigEntry`, registrerar samtliga lyssnare/timers via `entry.async_on_unload`, har `# Version:`-rad samt svenska docstrings/kommentarer i alla `.py`-filer, svensk `README.md`, giltig `LICENSE` och passerar `hassfest`, HACS/JSON, `ruff check .`, `ruff format --check`, `mypy` och `pytest` med 0 fel och 0 warnings.
- **AC-15 (Kostnad inklusive 25 % moms):** Sensorn `cost_incl_vat` (`"Kostnad (inkl. moms)"` på svenska, `"Cost (incl. VAT)"` på engelska) har `SensorDeviceClass.MONETARY`, `SensorStateClass.TOTAL`, `SEK` och precision `2`, beräknar värdet som `total_cost_sek * 1.25` med full flyttalsprecision samt hanterar icke-finita eller saknade basvärden (`None`, `NaN`, `inf`) defensivt. Befintlig kostnadssensor exkl. moms (`cost`) lämnas oförändrad.
- **AC-16 (Startvärden i `OptionsFlow` & Nollställning av dessa):** I `OptionsFlow` finns fälten `initial_energy_kwh` (default `0.0` kWh) och `initial_cost_sek` (default `0.0` SEK exkl. moms). När startvärden anges eller ändras efter att mätning påbörjats adderas mellanskillnaden (`nytt - gammalt`) korrekt till `total_energy_kwh` och `total_cost_sek` (och därmed `total_cost_sek * 1.25` för momssensorn) utan dubbelräkning vid efterföljande omladdningar. Vid nollställning via knapp eller `power_cost_tracker.reset` nollställs även `initial_energy_kwh` och `initial_cost_sek` till `0.0` i både koordinatorn och `entry.options`. Ogiltiga/negativa startvärden ger felnyckeln `invalid_initial_value`.

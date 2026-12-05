# Version: 2026-12-05 - Beräkningsmotor för Power Cost Tracker med multi-effektstöd
"""Beräkningsmotor med tidsintegrering och kantfallshantering för Power Cost Tracker."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_INITIAL_COST_SEK,
    CONF_INITIAL_ENERGY_KWH,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SURCHARGE_ENTITY,
    DEFAULT_INITIAL_COST_SEK,
    DEFAULT_INITIAL_ENERGY_KWH,
    DEFAULT_SURCHARGE_SEK_PER_KWH,
    HEARTBEAT_INTERVAL_SECONDS,
    VAT_MULTIPLIER,
)

if TYPE_CHECKING:
    from homeassistant.core import State

_LOGGER = logging.getLogger(__name__)


def normalize_entity_list(raw_value: Any) -> list[str]:
    """Normaliserar enskilt entitets-ID, stränglista eller tomt värde till unik lista.

    Används för bakåtkompatibilitet om en äldre konfiguration lagrat en enskild
    sträng för effektsensor i stället för en lista av entitets-ID:n.

    Parametrar:
        raw_value: Råvärde från konfiguration eller formulär (None, str eller lista).

    Returvärde:
        Deduplicerad lista av icke-tomma trimmade entitets-ID:n i ursprungsordning.
    """
    if raw_value is None:
        return []
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        return [stripped] if stripped else []
    if isinstance(raw_value, (bytes, bytearray, Mapping)) or not isinstance(
        raw_value, Iterable
    ):
        return []

    seen: set[str] = set()
    normalized: list[str] = []
    for item in raw_value:
        if not isinstance(item, str):
            continue
        stripped = item.strip()
        if stripped and stripped not in seen:
            seen.add(stripped)
            normalized.append(stripped)
    return normalized


def resolve_source_entities(
    entry: ConfigEntry,
) -> tuple[list[str], str, str | None]:
    """Löser ut konfigurerade källentiteter från options med fallback till data.

    Tar hänsyn till om användaren aktivt rensat listan med effektsensorer eller
    den valfria påslagsentiteten i OptionsFlow så att gamla värden i entry.data
    inte återaktiveras. Äldre enstaka strängvärden normaliseras till en lista.

    Parametrar:
        entry: Konfigurationsposten för integrationen.

    Returvärde:
        En tupel med (power_entities, price_entity, surcharge_entity).
    """
    options = entry.options
    data = entry.data

    # En tom lista [] i options betyder att användaren medvetet rensat alla effektsensorer.
    if CONF_POWER_ENTITY in options:
        raw_power = options[CONF_POWER_ENTITY]
    else:
        raw_power = data.get(CONF_POWER_ENTITY)
    power_entities = normalize_entity_list(raw_power)

    price_entity = str(options.get(CONF_PRICE_ENTITY) or data[CONF_PRICE_ENTITY])

    if CONF_SURCHARGE_ENTITY in options:
        raw_surcharge = options[CONF_SURCHARGE_ENTITY]
    elif CONF_POWER_ENTITY in options or CONF_PRICE_ENTITY in options:
        # Options sparades utan påslagsentitet, vilket betyder att användaren rensat den.
        raw_surcharge = None
    else:
        raw_surcharge = data.get(CONF_SURCHARGE_ENTITY)

    surcharge_entity = (
        raw_surcharge.strip()
        if isinstance(raw_surcharge, str) and raw_surcharge.strip()
        else None
    )
    return power_entities, price_entity, surcharge_entity


def resolve_initial_values(entry: ConfigEntry) -> tuple[float, float]:
    """Löser ut konfigurerade startvärden för energi (kWh) och kostnad exkl. moms (SEK).

    Parametrar:
        entry: Konfigurationsposten för integrationen.

    Returvärde:
        En tupel (initial_energy_kwh, initial_cost_sek), båda >= 0.0.
    """
    options = entry.options
    data = entry.data

    def _safe_non_negative(raw: object, default: float) -> float:
        """Tolkar ett lagrat startvärde defensivt till ett finit flyttal >= 0.0."""
        if isinstance(raw, bool):
            return default
        if isinstance(raw, (int, float)):
            val = float(raw)
        elif isinstance(raw, str):
            try:
                val = float(raw.strip())
            except ValueError:
                return default
        else:
            return default
        if not math.isfinite(val) or val < 0.0:
            return default
        return 0.0 if val == 0.0 else val

    raw_energy = options.get(
        CONF_INITIAL_ENERGY_KWH,
        data.get(CONF_INITIAL_ENERGY_KWH, DEFAULT_INITIAL_ENERGY_KWH),
    )
    raw_cost = options.get(
        CONF_INITIAL_COST_SEK,
        data.get(CONF_INITIAL_COST_SEK, DEFAULT_INITIAL_COST_SEK),
    )
    return (
        _safe_non_negative(raw_energy, DEFAULT_INITIAL_ENERGY_KWH),
        _safe_non_negative(raw_cost, DEFAULT_INITIAL_COST_SEK),
    )


def _parse_finite_float(raw_value: str | None) -> float | None:
    """Tolkar en tillståndssträng till ett finit flyttal, eller None vid ogiltigt värde.

    Avvisar unavailable, unknown, tomma strängar, icke-numerisk text samt NaN/inf.

    Parametrar:
        raw_value: Rå tillståndssträng från Home Assistant.

    Returvärde:
        Finit flyttal (normaliserat så -0.0 blir 0.0), eller None om värdet är ogiltigt.
    """
    if raw_value is None:
        return None
    stripped = raw_value.strip()
    if not stripped or stripped.lower() in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        value = float(stripped)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    # Undvik negativ nolla (-0.0) i tillstånd och jämförelser.
    return 0.0 if value == 0.0 else value


def _normalize_power_to_w(state: State | None, entity_id: str) -> float | None:
    """Läser av och normaliserar en effektsensors tillstånd till Watt (W).

    Stödjer både W och kW (samt saknad enhet som W) så att flera sensorer
    med blandade effektenheter kan summeras med full precision före kW-omvandling.

    Parametrar:
        state: Senaste State-objekt för effektsensorn.
        entity_id: Entitets-ID för loggning vid okänd enhet.

    Returvärde:
        Effekt i W, eller None om tillståndet saknas/är ogiltigt eller har okänd enhet.
    """
    if state is None:
        return None
    value = _parse_finite_float(state.state)
    if value is None:
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    # Saknad enhet tolkas som Watt enligt specifikationen.
    if unit is None or (isinstance(unit, str) and not unit.strip()):
        return 0.0 if value == 0.0 else value

    if isinstance(unit, str):
        unit_lower = unit.strip().lower()
        if unit_lower == "w":
            return 0.0 if value == 0.0 else value
        if unit_lower == "kw":
            watts = value * 1000.0
            if not math.isfinite(watts):
                return None
            return 0.0 if watts == 0.0 else watts

    _LOGGER.warning(
        "Effektenheten '%s' stöds inte för %s; hoppar över sensorn",
        unit,
        entity_id,
    )
    return None


def calculate_total_power_kw(
    hass: HomeAssistant, power_entities: Sequence[str]
) -> float | None:
    """Summerar normaliserad effekt i kW från alla giltiga valda effektsensorer.

    Tom lista returnerar 0.0 kW. Enskilda sensorer som saknas, är unavailable,
    unknown, icke-numeriska eller har okänd enhet hoppas över utan att påverka
    övriga giltiga sensorer. Sensorer i W och kW summeras först i W och
    konverteras sedan gemensamt till kW med full flyttalsprecision.

    Parametrar:
        hass: Home Assistant-instansen.
        power_entities: Sekvens av entitets-ID:n för valda effektsensorer.

    Returvärde:
        Normaliserad effektsumma i kW, eller None om minst en sensor är vald
        men samtliga saknar giltigt värde.
    """
    if not power_entities:
        return 0.0

    total_watts = 0.0
    valid_power_sensors = 0
    for entity_id in power_entities:
        watts = _normalize_power_to_w(
            hass.states.get(entity_id),
            entity_id,
        )
        if watts is not None:
            total_watts += watts
            valid_power_sensors += 1

    if valid_power_sensors == 0 or not math.isfinite(total_watts):
        return None

    normalized_kw = total_watts / 1000.0
    return 0.0 if normalized_kw == 0.0 else normalized_kw


def _normalize_price_to_sek_per_kwh(state: State | None) -> float | None:
    """Läser av och normaliserar en pris- eller påslagsentitet till SEK/kWh.

    Parametrar:
        state: Senaste State-objekt för elpris- eller påslagsentiteten.

    Returvärde:
        Pris i SEK/kWh (öre/c konverteras via division med 100), eller None om ogiltigt.
    """
    if state is None:
        return None
    value = _parse_finite_float(state.state)
    if value is None:
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if isinstance(unit, str):
        unit_lower = unit.strip().lower()
        # Konvertera öre, ore eller cent per kWh till kronor/SEK per kWh.
        if "öre" in unit_lower or "ore" in unit_lower or "c/" in unit_lower:
            normalized = value / 100.0
            return 0.0 if normalized == 0.0 else normalized

    return value


def _multiply_with_vat(value: float | None) -> float | None:
    """Multiplicerar ett belopp med momsfaktorn (1.25) med defensiv kontroll.

    Returnerar None om basvärdet saknas eller inte är ett finit flyttal.

    Parametrar:
        value: Belopp exklusive moms, eller None.

    Returvärde:
        Belopp inklusive 25 % moms (normaliserat så -0.0 blir 0.0), eller None.
    """
    if value is None or not math.isfinite(value):
        return None
    incl_vat = value * VAT_MULTIPLIER
    if not math.isfinite(incl_vat):
        return None
    return 0.0 if incl_vat == 0.0 else incl_vat


class PowerCostTrackerCoordinator:
    """Koordinator som integrerar och ackumulerar energi (kWh) och elkostnad (SEK)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initierar beräkningsmotorn för en konfigurationspost.

        Parametrar:
            hass: Home Assistant-instansen.
            entry: Konfigurationsposten med valda källentiteter.
        """
        self.hass = hass
        self.entry = entry
        (
            self.power_entities,
            self.price_entity,
            self.surcharge_entity,
        ) = resolve_source_entities(entry)

        self.initial_energy_kwh, self.initial_cost_sek = resolve_initial_values(entry)
        self._total_power_kw: float | None = None
        self.last_valid_power_kw: float | None = None
        self.last_valid_total_price: float | None = None
        self.last_update: datetime | None = None
        self.total_energy_kwh: float = self.initial_energy_kwh
        self.total_cost_sek: float = self.initial_cost_sek
        self.last_reset: datetime = dt_util.utcnow()

        self._listeners: list[Callable[[], None]] = []
        self._unsub_callbacks: list[Callable[[], None]] = []
        self._started: bool = False
        self._cost_restored: bool = False
        self._last_reset_restored: bool = False
        self._suppress_next_reload: bool = False

    @property
    def total_power_kw(self) -> float | None:
        """Returnerar aktuell summerad totaleffekt i kW från valda effektsensorer."""
        return self._total_power_kw

    @property
    def power_kw(self) -> float | None:
        """Returnerar aktuell normaliserad effekt i kW för aktiv integrering, eller None vid paus."""
        return self.last_valid_power_kw

    @property
    def total_price_sek_per_kwh(self) -> float | None:
        """Returnerar aktuellt sammanlagt timpris i SEK/kWh, eller None vid paus."""
        return self.last_valid_total_price

    @property
    def cost_rate_sek_per_hour(self) -> float | None:
        """Returnerar aktuell kostnadstakt i SEK/h, eller None vid paus."""
        if self.last_valid_power_kw is None or self.last_valid_total_price is None:
            return None
        rate = self.last_valid_power_kw * self.last_valid_total_price
        return 0.0 if rate == 0.0 else rate

    @property
    def total_cost_incl_vat_sek(self) -> float | None:
        """Returnerar ackumulerad elkostnad inklusive 25 % moms i SEK, eller None vid ogiltigt basvärde."""
        return _multiply_with_vat(self.total_cost_sek)

    @property
    def total_price_incl_vat_sek_per_kwh(self) -> float | None:
        """Returnerar aktuellt sammanlagt timpris inklusive 25 % moms i SEK/kWh, eller None vid paus."""
        return _multiply_with_vat(self.last_valid_total_price)

    @property
    def cost_rate_incl_vat_sek_per_hour(self) -> float | None:
        """Returnerar aktuell kostnadstakt inklusive 25 % moms i SEK/h, eller None vid paus."""
        return _multiply_with_vat(self.cost_rate_sek_per_hour)

    @callback
    def async_add_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Registrerar en entitetslyssnare som anropas när tillståndet uppdateras.

        Parametrar:
            update_callback: Synkron callback-funktion som uppdaterar entiteten.

        Returvärde:
            Avregistreringsfunktion som tar bort lyssnaren.
        """
        self._listeners.append(update_callback)

        @callback
        def _remove_listener() -> None:
            """Tar bort den registrerade entitetslyssnaren vid avslut."""
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _remove_listener

    @callback
    def _notify_listeners(self) -> None:
        """Notifierar alla registrerade entitetslyssnare om att skriva nytt tillstånd."""
        for listener in list(self._listeners):
            listener()

    @callback
    def restore_cost(
        self, total_cost_sek: float, last_reset: datetime | None = None
    ) -> None:
        """Återställer ackumulerad kostnad och valfri last_reset från RestoreSensor.

        Parametrar:
            total_cost_sek: Återställd totalkostnad i SEK.
            last_reset: Återställd UTC-tidsstämpel för senaste nollställning.
        """
        updated = False
        if math.isfinite(total_cost_sek):
            self.total_cost_sek = total_cost_sek
            self._cost_restored = True
            updated = True
        if last_reset is not None:
            self.last_reset = dt_util.as_utc(last_reset)
            self._last_reset_restored = True
            updated = True
        if updated:
            self._notify_listeners()

    @callback
    def restore_cost_incl_vat(
        self, total_cost_incl_vat_sek: float, last_reset: datetime | None = None
    ) -> None:
        """Återställer bas-kostnad från momssensorn om primär kostnadssensor saknade cache.

        Används som reservväg vid omstart om bara momssensorn hade ett sparat
        värde; skriver aldrig över en redan återställd bas-kostnad exkl. moms.

        Parametrar:
            total_cost_incl_vat_sek: Återställd totalkostnad inklusive 25 % moms.
            last_reset: Återställd UTC-tidsstämpel för senaste nollställning.
        """
        # Skriv endast tillbaka till bas-kostnaden om kostnadssensorn exkl. moms
        # inte redan återställt ett giltigt värde, så dubbelåterställning undviks.
        updated = False
        if not self._cost_restored and math.isfinite(total_cost_incl_vat_sek):
            base_cost = total_cost_incl_vat_sek / VAT_MULTIPLIER
            if math.isfinite(base_cost):
                self.total_cost_sek = 0.0 if base_cost == 0.0 else base_cost
                self._cost_restored = True
                updated = True
        if last_reset is not None and not self._last_reset_restored:
            self.last_reset = dt_util.as_utc(last_reset)
            self._last_reset_restored = True
            updated = True
        # Notifiera redan registrerade syskonsensorer så deras tillstånd i HA synkroniseras.
        if updated:
            self._notify_listeners()

    @callback
    def restore_energy(
        self, total_energy_kwh: float, last_reset: datetime | None = None
    ) -> None:
        """Återställer ackumulerad energi och valfri last_reset från RestoreSensor.

        Parametrar:
            total_energy_kwh: Återställd total energi i kWh.
            last_reset: Återställd UTC-tidsstämpel för senaste nollställning.
        """
        updated = False
        if math.isfinite(total_energy_kwh):
            self.total_energy_kwh = total_energy_kwh
            updated = True
        if last_reset is not None:
            self.last_reset = dt_util.as_utc(last_reset)
            self._last_reset_restored = True
            updated = True
        if updated:
            self._notify_listeners()

    @callback
    def async_start(self) -> None:
        """Läser in aktuella källsensorer och startar tillstånds- och timerlyssnare."""
        if self._started:
            return

        # Läs in aktuella källvärden direkt utan att räkna tid före uppstart.
        self.async_refresh_sources()

        # Spåra alla unika valda effektsensorer samt pris- och eventuell påslagsentitet.
        tracked_entities = list(
            dict.fromkeys(
                [
                    *self.power_entities,
                    self.price_entity,
                    *(
                        [self.surcharge_entity]
                        if self.surcharge_entity is not None
                        else []
                    ),
                ]
            )
        )

        self._unsub_callbacks.append(
            async_track_state_change_event(
                self.hass,
                tracked_entities,
                self._handle_source_state_change,
            )
        )
        self._unsub_callbacks.append(
            async_track_time_interval(
                self.hass,
                self._handle_heartbeat,
                timedelta(seconds=HEARTBEAT_INTERVAL_SECONDS),
            )
        )
        self._started = True

    @callback
    def async_unload(self) -> None:
        """Avregistrerar samtliga källsensorlyssnare och 60-sekunderstimern."""
        while self._unsub_callbacks:
            unsub = self._unsub_callbacks.pop()
            unsub()
        self._started = False

    @callback
    def async_refresh_sources(self, now: datetime | None = None) -> None:
        """Läser källentiteter synkront och sätter starttidsstämpel utan retroaktiv integrering.

        Parametrar:
            now: Valfri referenstidpunkt (används främst i tester), annars UTC nu.
        """
        current_time = dt_util.as_utc(now) if now is not None else dt_util.utcnow()
        power_kw, total_price, raw_total_power_kw = self._read_sources()
        self._total_power_kw = raw_total_power_kw
        self.last_valid_power_kw = power_kw
        self.last_valid_total_price = total_price
        self.last_update = current_time
        self._notify_listeners()

    @callback
    def _read_sources(self) -> tuple[float | None, float | None, float | None]:
        """Läser, konverterar och summerar effektsensorer samt elpris och påslag.

        Använder calculate_total_power_kw() så att totaleffektsensorn i kW och
        kostnads-/energiberäkningen alltid utgår från samma normaliserade effektsumma.

        Returvärde:
            En tupel med (integration_power_kw, integration_total_price, raw_total_power_kw).
        """
        raw_total_power_kw = calculate_total_power_kw(self.hass, self.power_entities)

        price_sek = _normalize_price_to_sek_per_kwh(
            self.hass.states.get(self.price_entity)
        )
        if self.surcharge_entity is not None:
            surcharge_sek = _normalize_price_to_sek_per_kwh(
                self.hass.states.get(self.surcharge_entity)
            )
        else:
            surcharge_sek = DEFAULT_SURCHARGE_SEK_PER_KWH

        if raw_total_power_kw is None or price_sek is None or surcharge_sek is None:
            return None, None, raw_total_power_kw

        total_price = price_sek + surcharge_sek
        if not math.isfinite(total_price):
            return None, None, raw_total_power_kw
        return (
            raw_total_power_kw,
            (0.0 if total_price == 0.0 else total_price),
            raw_total_power_kw,
        )

    @callback
    def _integrate_until(self, current_time: datetime) -> None:
        """Integrerar energi och kostnad fram till current_time med vänster Riemann-summa.

        Använder de senast kända giltiga värdena som gällde under intervallet
        [last_update, current_time] och ackumulerar med full flyttalsprecision.

        Parametrar:
            current_time: Sluttidpunkt (UTC) för det passerade tidsintervallet.
        """
        if (
            self.last_valid_power_kw is not None
            and self.last_valid_total_price is not None
            and self.last_update is not None
        ):
            dt_seconds = (current_time - self.last_update).total_seconds()
            if dt_seconds > 0:
                # Omvandla sekunder till timmar (dt / 3600) för att få kWh och därefter SEK.
                delta_energy = self.last_valid_power_kw * (dt_seconds / 3600.0)
                delta_cost = delta_energy * self.last_valid_total_price
                self.total_energy_kwh += delta_energy
                self.total_cost_sek += delta_cost

    @callback
    def _process_update(
        self, now: datetime | None = None, *, is_heartbeat: bool = False
    ) -> None:
        """Slutför föregående intervall, läser nya källvärden och uppdaterar sensorer.

        Parametrar:
            now: Valfri UTC-tidpunkt för beräkningen.
            is_heartbeat: True om uppdateringen triggades av 60-sekunderspulsen.
        """
        current_time = dt_util.as_utc(now) if now is not None else dt_util.utcnow()

        # Räkna alltid klart intervallet fram till nu innan nya/ogiltiga värden läses in.
        self._integrate_until(current_time)

        prev_power_kw = self.last_valid_power_kw
        prev_total_price = self.last_valid_total_price
        prev_total_power_kw = self._total_power_kw
        new_power_kw, new_total_price, new_total_power_kw = self._read_sources()
        self._total_power_kw = new_total_power_kw
        self.last_update = current_time

        if new_power_kw is None or new_total_price is None:
            # Pausa integreringen vid avbrott, men notifiera vid övergång till paus
            # eller när totaleffekten i kW ändras medan pris/påslag är ogiltigt.
            was_valid = prev_power_kw is not None or prev_total_price is not None
            self.last_valid_power_kw = None
            self.last_valid_total_price = None
            if was_valid or new_total_power_kw != prev_total_power_kw:
                self._notify_listeners()
            return

        self.last_valid_power_kw = new_power_kw
        self.last_valid_total_price = new_total_price

        # Databasoptimering: hoppa över onödiga skrivningar när effekten förblir 0.0 W
        # och värdena är oförändrade, så att Home Assistants Recorder skonas.
        if (
            prev_power_kw is not None
            and prev_total_price is not None
            and prev_power_kw == 0.0
            and new_power_kw == 0.0
            and (is_heartbeat or new_total_price == prev_total_price)
        ):
            return

        self._notify_listeners()

    @callback
    def _handle_source_state_change(self, event: Event[EventStateChangedData]) -> None:
        """Callback som körs när en spårad källentitet ändrar tillstånd.

        Parametrar:
            event: Tillståndsändringshändelsen från Home Assistant.
        """
        self._process_update(now=dt_util.utcnow(), is_heartbeat=False)

    @callback
    def _handle_heartbeat(self, now: datetime) -> None:
        """Callback som körs var 60:e sekund för kontinuerlig integrering.

        Parametrar:
            now: Tidpunkten som skickas från async_track_time_interval.
        """
        self._process_update(now=now, is_heartbeat=True)

    async def async_reset(self) -> None:
        """Slutför pågående intervall och nollställer energi, kostnad samt startvärden."""
        now = dt_util.utcnow()
        # Integrera eventuellt återstående delintervall fram till exakt nollställningsögonblick.
        self._integrate_until(now)

        new_power_kw, new_total_price, raw_total_power_kw = self._read_sources()
        self._total_power_kw = raw_total_power_kw
        self.last_valid_power_kw = new_power_kw
        self.last_valid_total_price = new_total_price
        self.total_energy_kwh = 0.0
        self.total_cost_sek = 0.0
        self.initial_energy_kwh = 0.0
        self.initial_cost_sek = 0.0
        self.last_reset = now
        self.last_update = now
        self._notify_listeners()

        # Nollställ även de konfigurerade startvärdena i entry.options så att
        # inställningsdialogen visar 0.0 efter nollställning utan att ladda om entryn.
        if self.hass.config_entries.async_get_entry(self.entry.entry_id) is not None:
            current_opt_energy = self.entry.options.get(
                CONF_INITIAL_ENERGY_KWH, DEFAULT_INITIAL_ENERGY_KWH
            )
            current_opt_cost = self.entry.options.get(
                CONF_INITIAL_COST_SEK, DEFAULT_INITIAL_COST_SEK
            )
            has_nonzero_data = (
                self.entry.data.get(CONF_INITIAL_ENERGY_KWH, 0.0) != 0.0
                or self.entry.data.get(CONF_INITIAL_COST_SEK, 0.0) != 0.0
            )
            if (
                current_opt_energy != DEFAULT_INITIAL_ENERGY_KWH
                or current_opt_cost != DEFAULT_INITIAL_COST_SEK
                or (
                    has_nonzero_data
                    and (
                        CONF_INITIAL_ENERGY_KWH not in self.entry.options
                        or CONF_INITIAL_COST_SEK not in self.entry.options
                    )
                )
            ):
                updated_options = dict(self.entry.options)
                updated_options[CONF_INITIAL_ENERGY_KWH] = DEFAULT_INITIAL_ENERGY_KWH
                updated_options[CONF_INITIAL_COST_SEK] = DEFAULT_INITIAL_COST_SEK
                self._suppress_next_reload = True
                if not self.hass.config_entries.async_update_entry(
                    self.entry, options=updated_options
                ):
                    self._suppress_next_reload = False

    @callback
    def apply_initial_values(
        self, new_initial_energy_kwh: float, new_initial_cost_sek: float
    ) -> None:
        """Adderar förändringen i startvärden ovanpå pågående mätning före omladdning.

        Genom att bara lägga till mellanskillnaden (nytt - tidigare startvärde)
        kan historiska värden läggas in efter påbörjad mätning utan att tidigare
        uppmätt förbrukning tappas eller dubbelräknas vid framtida ändringar.

        Parametrar:
            new_initial_energy_kwh: Nytt startvärde för energi i kWh.
            new_initial_cost_sek: Nytt startvärde för kostnad exkl. moms i SEK.
        """
        prev_energy = self.total_energy_kwh
        prev_cost = self.total_cost_sek
        now = dt_util.utcnow()
        self._integrate_until(now)
        self.last_update = now

        delta_energy = new_initial_energy_kwh - self.initial_energy_kwh
        delta_cost = new_initial_cost_sek - self.initial_cost_sek
        if delta_energy != 0.0 or delta_cost != 0.0:
            self.total_energy_kwh += delta_energy
            self.total_cost_sek += delta_cost
            self.initial_energy_kwh = new_initial_energy_kwh
            self.initial_cost_sek = new_initial_cost_sek

        if self.total_energy_kwh != prev_energy or self.total_cost_sek != prev_cost:
            self._notify_listeners()

    @callback
    def consume_suppress_reload(self) -> bool:
        """Returnerar True om pågående options-uppdatering kom från async_reset()."""
        if self._suppress_next_reload:
            self._suppress_next_reload = False
            return True
        return False

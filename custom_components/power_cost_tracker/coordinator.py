# Version: 2026-12-06 - Beräkningsmotor med multi-effekt, kostnadstakt och körningsspårare
"""Beräkningsmotor med tidsintegrering, körningsspårare och kantfallshantering."""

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
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ENABLE_SESSION_TRACKER,
    CONF_INITIAL_COST_SEK,
    CONF_INITIAL_ENERGY_KWH,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SESSION_FINISH_DELAY_MIN,
    CONF_SESSION_START_THRESHOLD_W,
    CONF_SESSION_STOP_THRESHOLD_W,
    CONF_SURCHARGE_ENTITY,
    DEFAULT_ENABLE_SESSION_TRACKER,
    DEFAULT_INITIAL_COST_SEK,
    DEFAULT_INITIAL_ENERGY_KWH,
    DEFAULT_SESSION_FINISH_DELAY_MIN,
    DEFAULT_SESSION_START_THRESHOLD_W,
    DEFAULT_SESSION_STOP_THRESHOLD_W,
    DEFAULT_SURCHARGE_SEK_PER_KWH,
    DOMAIN,
    EVENT_SESSION_FINISHED,
    EVENT_SESSION_STARTED,
    HEARTBEAT_INTERVAL_SECONDS,
    LEGACY_CONF_SESSION_THRESHOLD_W,
    VAT_MULTIPLIER,
)

if TYPE_CHECKING:
    from homeassistant.core import State


@callback
def resolve_entry_device(hass: HomeAssistant, entry_id: str) -> dr.DeviceEntry | None:
    """Hämtar enhetsposten i device_registry utan utfasade anrop i nyare HA Core.

    Använder async_get_device_by_identifier i moderna Home Assistant-versioner
    och faller tillbaka till async_get_device i äldre stabila versioner.

    Parametrar:
        hass: Home Assistant-instansen.
        entry_id: Konfigurationspostens unika entry_id.

    Returvärde:
        Matchande DeviceEntry om enheten finns registrerad, annars None.
    """
    dev_reg = dr.async_get(hass)
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        return dev_reg.async_get_device_by_identifier((DOMAIN, entry_id), entry_id)
    return dev_reg.async_get_device(identifiers={(DOMAIN, entry_id)})


_LOGGER = logging.getLogger(__name__)


def _safe_non_negative_setting(raw: object, default: float) -> float:
    """Tolkar ett lagrat inställningsvärde defensivt till ett finit flyttal >= 0.0.

    Parametrar:
        raw: Råvärde från entry.options eller entry.data.
        default: Standardvärde om råvärdet saknas eller är ogiltigt.

    Returvärde:
        Finit flyttal >= 0.0 (normaliserat så -0.0 blir 0.0).
    """
    if isinstance(raw, bool):
        return default
    if isinstance(raw, (int, float)):
        val = float(raw)
    elif isinstance(raw, str):
        try:
            val = float(raw.strip().replace(",", "."))
        except ValueError:
            return default
    else:
        return default
    if not math.isfinite(val) or val < 0.0:
        return default
    return 0.0 if val == 0.0 else val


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

    raw_energy = options.get(
        CONF_INITIAL_ENERGY_KWH,
        data.get(CONF_INITIAL_ENERGY_KWH, DEFAULT_INITIAL_ENERGY_KWH),
    )
    raw_cost = options.get(
        CONF_INITIAL_COST_SEK,
        data.get(CONF_INITIAL_COST_SEK, DEFAULT_INITIAL_COST_SEK),
    )
    return (
        _safe_non_negative_setting(raw_energy, DEFAULT_INITIAL_ENERGY_KWH),
        _safe_non_negative_setting(raw_cost, DEFAULT_INITIAL_COST_SEK),
    )


def resolve_session_settings(entry: ConfigEntry) -> tuple[bool, float, float, float]:
    """Löser ut inställningar för körningsspåraren från options med fallback till data.

    Parametrar:
        entry: Konfigurationsposten för integrationen.

    Returvärde:
        En tupel (enable_session_tracker, start_threshold_w, stop_threshold_w, finish_delay_minutes).
    """
    options = entry.options
    data = entry.data

    raw_enabled = options.get(
        CONF_ENABLE_SESSION_TRACKER,
        data.get(CONF_ENABLE_SESSION_TRACKER, DEFAULT_ENABLE_SESSION_TRACKER),
    )
    enabled = (
        raw_enabled if isinstance(raw_enabled, bool) else DEFAULT_ENABLE_SESSION_TRACKER
    )

    raw_start_threshold = options.get(
        CONF_SESSION_START_THRESHOLD_W,
        data.get(
            CONF_SESSION_START_THRESHOLD_W,
            options.get(
                LEGACY_CONF_SESSION_THRESHOLD_W,
                data.get(
                    LEGACY_CONF_SESSION_THRESHOLD_W, DEFAULT_SESSION_START_THRESHOLD_W
                ),
            ),
        ),
    )
    start_threshold_w = _safe_non_negative_setting(
        raw_start_threshold, DEFAULT_SESSION_START_THRESHOLD_W
    )

    default_stop = min(DEFAULT_SESSION_STOP_THRESHOLD_W, start_threshold_w)
    raw_stop_threshold = options.get(
        CONF_SESSION_STOP_THRESHOLD_W,
        data.get(CONF_SESSION_STOP_THRESHOLD_W, default_stop),
    )
    stop_threshold_w = min(
        _safe_non_negative_setting(raw_stop_threshold, default_stop),
        start_threshold_w,
    )

    raw_delay = options.get(
        CONF_SESSION_FINISH_DELAY_MIN,
        data.get(CONF_SESSION_FINISH_DELAY_MIN, DEFAULT_SESSION_FINISH_DELAY_MIN),
    )

    return (
        enabled,
        start_threshold_w,
        stop_threshold_w,
        _safe_non_negative_setting(raw_delay, DEFAULT_SESSION_FINISH_DELAY_MIN),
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
    """Koordinator som integrerar energi, kostnad, kostnadstakt och enskilda körningar."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initierar beräkningsmotorn för en konfigurationspost.

        Parametrar:
            hass: Home Assistant-instansen.
            entry: Konfigurationsposten med valda källentiteter och inställningar.
        """
        self.hass = hass
        self.entry = entry
        (
            self.power_entities,
            self.price_entity,
            self.surcharge_entity,
        ) = resolve_source_entities(entry)

        self.initial_energy_kwh, self.initial_cost_sek = resolve_initial_values(entry)
        (
            self.enable_session_tracker,
            self.session_start_threshold_w,
            self.session_stop_threshold_w,
            self.session_finish_delay_minutes,
        ) = resolve_session_settings(entry)

        now = dt_util.utcnow()
        self._total_power_kw: float | None = None
        self.last_valid_power_kw: float | None = None
        self.last_valid_total_price: float | None = None
        self.last_update: datetime | None = None
        self.total_energy_kwh: float = self.initial_energy_kwh
        self.total_cost_sek: float = self.initial_cost_sek
        self.last_reset: datetime = now

        # Tillstånd för den valfria körningsspåraren (Session Tracker).
        self.session_active: bool = False
        self.session_waiting_for_finish: bool = False
        self.session_below_threshold_since: datetime | None = None
        self.session_started_at: datetime | None = None
        self.session_finished_at: datetime | None = None
        self.session_last_reset: datetime = now
        self.session_duration_seconds: float = 0.0
        self.session_energy_kwh: float = 0.0
        self.session_cost_sek: float = 0.0

        self._listeners: list[Callable[[], None]] = []
        self._unsub_callbacks: list[Callable[[], None]] = []
        self._unsub_session_timer: Callable[[], None] | None = None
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

    @property
    def session_cost_incl_vat_sek(self) -> float | None:
        """Returnerar körningens kostnad inklusive 25 % moms i SEK."""
        return _multiply_with_vat(self.session_cost_sek)

    @callback
    def _resolve_device_id(self) -> str | None:
        """Hämtar registrerat Home Assistant device_id för denna mätpunkt, eller None."""
        device = resolve_entry_device(self.hass, self.entry.entry_id)
        return device.id if device is not None else None

    @callback
    def _cancel_session_timer(self) -> None:
        """Avbokar en eventuell aktiv avslutningstimer för körningsspåraren."""
        if self._unsub_session_timer is not None:
            unsub = self._unsub_session_timer
            self._unsub_session_timer = None
            unsub()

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
    def restore_session_state(
        self,
        *,
        is_active: bool,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> None:
        """Återställer pågående/avslutad status och tidsstämplar för körningsspåraren.

        Parametrar:
            is_active: True om körningen var aktiv vid nedstängning.
            started_at: Återställd starttidpunkt för körningen i UTC, eller None.
            finished_at: Återställd sluttidpunkt för körningen i UTC, eller None.
        """
        self.session_active = is_active
        if started_at is not None:
            self.session_started_at = dt_util.as_utc(started_at)
        if finished_at is not None and not is_active:
            self.session_finished_at = dt_util.as_utc(finished_at)
        elif is_active:
            self.session_finished_at = None
        self._notify_listeners()

    @callback
    def restore_session_duration(
        self,
        duration_seconds: float | None,
        last_reset: datetime | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> None:
        """Återställer körningstid och associerade tidsstämplar från RestoreSensor.

        Parametrar:
            duration_seconds: Återställd körningstid i sekunder, eller None.
            last_reset: Återställd last_reset-tidpunkt i UTC, eller None.
            started_at: Återställd starttidpunkt om den ännu inte satts.
            finished_at: Återställd sluttidpunkt om den ännu inte satts.
        """
        updated = False
        if (
            duration_seconds is not None
            and math.isfinite(duration_seconds)
            and duration_seconds >= 0.0
        ):
            self.session_duration_seconds = (
                0.0 if duration_seconds == 0.0 else duration_seconds
            )
            updated = True
        if last_reset is not None:
            self.session_last_reset = dt_util.as_utc(last_reset)
            updated = True
        if started_at is not None and self.session_started_at is None:
            self.session_started_at = dt_util.as_utc(started_at)
            updated = True
        if (
            finished_at is not None
            and self.session_finished_at is None
            and not self.session_active
        ):
            self.session_finished_at = dt_util.as_utc(finished_at)
            updated = True
        if updated:
            self._notify_listeners()

    @callback
    def restore_session_energy(
        self,
        energy_kwh: float | None,
        last_reset: datetime | None = None,
    ) -> None:
        """Återställer körningens energiförbrukning i kWh från RestoreSensor.

        Parametrar:
            energy_kwh: Återställd körningsenergi i kWh, eller None.
            last_reset: Återställd last_reset-tidpunkt i UTC, eller None.
        """
        updated = False
        if energy_kwh is not None and math.isfinite(energy_kwh):
            self.session_energy_kwh = 0.0 if energy_kwh == 0.0 else energy_kwh
            updated = True
        if last_reset is not None:
            self.session_last_reset = dt_util.as_utc(last_reset)
            updated = True
        if updated:
            self._notify_listeners()

    @callback
    def restore_session_cost(
        self,
        cost_incl_vat_sek: float | None,
        cost_excl_vat_sek: float | None = None,
        last_reset: datetime | None = None,
    ) -> None:
        """Återställer körningens kostnad från RestoreSensor.

        Använder sparat exkl.-momsattribut om det finns för högsta precision,
        annars divideras återställt inkl.-momsvärde med momsfaktorn (1.25).

        Parametrar:
            cost_incl_vat_sek: Återställd körningskostnad inkl. moms i SEK, eller None.
            cost_excl_vat_sek: Återställd körningskostnad exkl. moms i SEK, eller None.
            last_reset: Återställd last_reset-tidpunkt i UTC, eller None.
        """
        updated = False
        if cost_excl_vat_sek is not None and math.isfinite(cost_excl_vat_sek):
            self.session_cost_sek = (
                0.0 if cost_excl_vat_sek == 0.0 else cost_excl_vat_sek
            )
            updated = True
        elif cost_incl_vat_sek is not None and math.isfinite(cost_incl_vat_sek):
            base = cost_incl_vat_sek / VAT_MULTIPLIER
            if math.isfinite(base):
                self.session_cost_sek = 0.0 if base == 0.0 else base
                updated = True
        if last_reset is not None:
            self.session_last_reset = dt_util.as_utc(last_reset)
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
    def async_evaluate_initial_session(self, now: datetime | None = None) -> None:
        """Utvärderar initialt körningsläge efter att enhet och RestoreEntity laddats.

        Om en körning återställdes som aktiv återupptas den utan dubbelt startevent
        (och avslutningsfördröjning startas om effekten nu ligger på/under tröskeln).
        Om ingen körning pågick men effekten redan överstiger tröskeln startas en
        ny körning med korrekt registrerat device_id.

        Parametrar:
            now: Valfri referenstidpunkt i UTC, annars nuvarande UTC-tid.
        """
        if not self.enable_session_tracker:
            return

        current_time = dt_util.as_utc(now) if now is not None else dt_util.utcnow()
        changed = self._update_session_state(current_time, self._total_power_kw)
        if changed:
            self._notify_listeners()

    @callback
    def async_unload(self) -> None:
        """Avregistrerar samtliga källsensorlyssnare, pulstimer och körningstimer."""
        self._cancel_session_timer()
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
        """Integrerar totaler och eventuell pågående körning fram till current_time.

        Använder vänster Riemann-summa med de senast kända giltiga värdena under
        intervallet [last_update, current_time] och full intern flyttalsprecision.

        Parametrar:
            current_time: Sluttidpunkt (UTC) för det passerade tidsintervallet.
        """
        if self.last_update is None:
            return

        dt_seconds = (current_time - self.last_update).total_seconds()
        if dt_seconds <= 0:
            return

        # Om en körning pågår tickar körningstiden alltid under intervallet
        # (inklusive under vänteminuterna innan körningen räknas som avslutad).
        if self.enable_session_tracker and self.session_active:
            self.session_duration_seconds += dt_seconds

        if (
            self.last_valid_power_kw is not None
            and self.last_valid_total_price is not None
        ):
            # Omvandla sekunder till timmar (dt / 3600) för att få kWh och därefter SEK.
            delta_energy = self.last_valid_power_kw * (dt_seconds / 3600.0)
            delta_cost = delta_energy * self.last_valid_total_price
            self.total_energy_kwh += delta_energy
            self.total_cost_sek += delta_cost

            if self.enable_session_tracker and self.session_active:
                self.session_energy_kwh += delta_energy
                self.session_cost_sek += delta_cost

    @callback
    def _start_session(self, current_time: datetime, power_w: float) -> None:
        """Startar en ny körning, nollställer körningsräknarna och skickar startevent.

        Parametrar:
            current_time: Starttidpunkt i UTC.
            power_w: Aktuell summerad effekt i Watt vid körningsstart.
        """
        self._cancel_session_timer()
        self.session_active = True
        self.session_waiting_for_finish = False
        self.session_below_threshold_since = None
        self.session_started_at = current_time
        self.session_finished_at = None
        self.session_last_reset = current_time
        self.session_duration_seconds = 0.0
        self.session_energy_kwh = 0.0
        self.session_cost_sek = 0.0

        self.hass.bus.async_fire(
            EVENT_SESSION_STARTED,
            {
                "entry_id": self.entry.entry_id,
                "device_id": self._resolve_device_id(),
                "name": self.entry.title,
                "started_at": current_time.isoformat(),
                "power_w": power_w,
                "start_threshold_w": self.session_start_threshold_w,
                "stop_threshold_w": self.session_stop_threshold_w,
            },
        )

    @callback
    def _finish_session(self, current_time: datetime) -> None:
        """Avslutar pågående körning, behåller slutvärden och skickar avslutsevent.

        Parametrar:
            current_time: Sluttidpunkt i UTC när körningen räknas som klar.
        """
        self._cancel_session_timer()
        self.session_active = False
        self.session_waiting_for_finish = False
        self.session_below_threshold_since = None
        self.session_finished_at = current_time

        cost_incl_vat = self.session_cost_incl_vat_sek
        self.hass.bus.async_fire(
            EVENT_SESSION_FINISHED,
            {
                "entry_id": self.entry.entry_id,
                "device_id": self._resolve_device_id(),
                "name": self.entry.title,
                "started_at": (
                    self.session_started_at.isoformat()
                    if self.session_started_at is not None
                    else None
                ),
                "finished_at": current_time.isoformat(),
                "duration_seconds": self.session_duration_seconds,
                "duration_minutes": round(self.session_duration_seconds / 60.0, 2),
                "energy_kwh": self.session_energy_kwh,
                "cost_sek": self.session_cost_sek,
                "cost_incl_vat_sek": (
                    cost_incl_vat if cost_incl_vat is not None else 0.0
                ),
            },
        )

    @callback
    def _handle_session_finish_timer(self, now: datetime) -> None:
        """Callback när väntetiden under tröskelvärdet löper ut för en körning.

        Parametrar:
            now: Tidpunkten som skickas från async_call_later.
        """
        self._unsub_session_timer = None
        self._process_update(now=now, is_heartbeat=False)

    @callback
    def _update_session_state(
        self, current_time: datetime, total_power_kw: float | None
    ) -> bool:
        """Uppdaterar körningsspårarens tillståndsmaskin utifrån aktuell effekt.

        Parametrar:
            current_time: Aktuell UTC-tidpunkt.
            total_power_kw: Aktuell summerad totaleffekt i kW, eller None vid sensorbortfall.

        Returvärde:
            True om körningens status eller vänteläge ändrades, annars False.
        """
        if not self.enable_session_tracker:
            return False

        # Vid tillfälligt bortfall av samtliga effektsensorer behålls en pågående
        # körning aktiv och eventuell nedräkning pausas tills effekten är känd igen.
        if total_power_kw is None:
            if self.session_waiting_for_finish:
                self._cancel_session_timer()
                self.session_waiting_for_finish = False
                self.session_below_threshold_since = None
                return True
            return False

        power_w = total_power_kw * 1000.0

        if not self.session_active:
            # En körning startar direkt så fort effekten passerar starttröskeln.
            if power_w > self.session_start_threshold_w:
                self._start_session(current_time, power_w)
                return True
            return False

        # Körning pågår: så länge effekten ligger över avslutningströskeln fortsätter
        # körningen (även i spannet mellan avslutningströskeln och starttröskeln).
        if power_w > self.session_stop_threshold_w:
            if self.session_waiting_for_finish:
                self._cancel_session_timer()
                self.session_waiting_for_finish = False
                self.session_below_threshold_since = None
                return True
            return False

        # Effekten ligger på eller under avslutningströskeln under pågående körning.
        if self.session_finish_delay_minutes <= 0.0:
            self._finish_session(current_time)
            return True

        delay_seconds = self.session_finish_delay_minutes * 60.0
        if (
            not self.session_waiting_for_finish
            or self.session_below_threshold_since is None
        ):
            self.session_waiting_for_finish = True
            self.session_below_threshold_since = current_time
            self._cancel_session_timer()
            self._unsub_session_timer = async_call_later(
                self.hass,
                delay_seconds,
                self._handle_session_finish_timer,
            )
            return True

        elapsed = (current_time - self.session_below_threshold_since).total_seconds()
        if elapsed + 1e-6 >= delay_seconds:
            self._finish_session(current_time)
            return True

        return False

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
        had_active_session = self.enable_session_tracker and self.session_active

        # Räkna alltid klart intervallet fram till nu innan nya/ogiltiga värden läses in.
        self._integrate_until(current_time)

        prev_power_kw = self.last_valid_power_kw
        prev_total_price = self.last_valid_total_price
        prev_total_power_kw = self._total_power_kw
        new_power_kw, new_total_price, new_total_power_kw = self._read_sources()
        self._total_power_kw = new_total_power_kw
        self.last_update = current_time

        session_changed = self._update_session_state(current_time, new_total_power_kw)
        session_needs_write = (
            session_changed
            or had_active_session
            or (self.enable_session_tracker and self.session_active)
        )

        if new_power_kw is None or new_total_price is None:
            # Pausa integreringen vid avbrott, men notifiera vid övergång till paus,
            # ändrad totaleffekt eller om en körning pågår/ändrats.
            was_valid = prev_power_kw is not None or prev_total_price is not None
            self.last_valid_power_kw = None
            self.last_valid_total_price = None
            if (
                was_valid
                or new_total_power_kw != prev_total_power_kw
                or session_needs_write
            ):
                self._notify_listeners()
            return

        self.last_valid_power_kw = new_power_kw
        self.last_valid_total_price = new_total_price

        # Databasoptimering: hoppa över onödiga skrivningar när effekten förblir 0.0 W,
        # värdena är oförändrade och ingen körning pågår/precis avslutats.
        if (
            not session_needs_write
            and prev_power_kw is not None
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
        """Slutför pågående intervall och nollställer totalenergi, totalkostnad och startvärden.

        Körningsspårarens data (pågående eller senaste körning) lämnas orörd enligt AC-7.
        """
        now = dt_util.utcnow()
        # Integrera återstående delintervall fram till exakt nollställningsögonblick.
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

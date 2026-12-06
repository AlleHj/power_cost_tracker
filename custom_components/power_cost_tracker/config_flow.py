# Version: 2026-12-06 - ConfigFlow och OptionsFlow med separat start- och avslutningströskel
"""Konfigurationsflöde (ConfigFlow och OptionsFlow) för Power Cost Tracker."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import probatio as vol
else:
    import voluptuous as vol
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import UnitOfEnergy, UnitOfPower, UnitOfTime
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
)

from .const import (
    ALLOWED_ENTITY_DOMAINS,
    CONF_ENABLE_SESSION_TRACKER,
    CONF_INITIAL_COST_SEK,
    CONF_INITIAL_ENERGY_KWH,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SESSION_FINISH_DELAY_MIN,
    CONF_SESSION_START_THRESHOLD_W,
    CONF_SESSION_STOP_THRESHOLD_W,
    CONF_SURCHARGE_ENTITY,
    CURRENCY_SEK,
    DEFAULT_ENABLE_SESSION_TRACKER,
    DEFAULT_INITIAL_COST_SEK,
    DEFAULT_INITIAL_ENERGY_KWH,
    DEFAULT_SESSION_FINISH_DELAY_MIN,
    DEFAULT_SESSION_START_THRESHOLD_W,
    DEFAULT_SESSION_STOP_THRESHOLD_W,
    DOMAIN,
    ERROR_ENTITY_NOT_FOUND,
    ERROR_INVALID_ENTITY_DOMAIN,
    ERROR_INVALID_INITIAL_VALUE,
    ERROR_INVALID_NAME,
    ERROR_INVALID_SESSION_VALUE,
    ERROR_STOP_ABOVE_START_THRESHOLD,
    LEGACY_CONF_SESSION_THRESHOLD_W,
    POWER_ENTITY_DOMAIN,
)
from .coordinator import normalize_entity_list


class _DomainValidatingEntitySelector(EntitySelector):
    """Entitetsväljare som överlåter domänkontroll till flödets egen validering.

    Genom att släppa igenom giltiga entitets-ID:n, entitetslistor och tomma
    valfria värden kan flödet returnera de exakta felnycklar som specifikationen
    kräver samt automatiskt normalisera äldre enstaka strängvärden till lista.
    """

    def __init__(
        self,
        config: EntitySelectorConfig | None = None,
        *,
        allow_empty: bool = False,
        allow_multiple: bool = False,
    ) -> None:
        """Initierar entitetsväljaren med valfritt stöd för tomt fält och lista.

        Parametrar:
            config: Selektorkonfiguration för tillåtna domäner och klasser i UI.
            allow_empty: Om True accepteras None eller tomt värde.
            allow_multiple: Om True hanteras indata som en lista av entitets-ID:n.
        """
        super().__init__(config)
        self._allow_empty = allow_empty
        self._allow_multiple = allow_multiple

    def __call__(self, data: Any) -> str | list[str]:
        """Validerar selektorns indata och delegerar domänkontroll till flödet.

        Parametrar:
            data: Rådata från användarens formulärinmatning.

        Returvärde:
            Rensad sträng, validerat entitets-ID eller lista av entitets-ID:n.
        """
        if self._allow_multiple:
            if data is None:
                return []
            # Bakåtkompatibel normalisering om äldre strängvärde skickas in.
            if isinstance(data, str):
                stripped = data.strip()
                if not stripped:
                    return []
                if valid_entity_id(stripped):
                    return [stripped]
                return super().__call__(data)
            if isinstance(data, list):
                normalized: list[str] = []
                for item in data:
                    if not isinstance(item, str):
                        return super().__call__(data)
                    stripped = item.strip()
                    if not valid_entity_id(stripped):
                        return super().__call__(data)
                    if stripped not in normalized:
                        normalized.append(stripped)
                return normalized
            return super().__call__(data)

        # Tillåt rensat/tomt valfritt fält så att användaren kan ta bort påslagsentitet.
        if self._allow_empty and (
            data is None or (isinstance(data, str) and not data.strip())
        ):
            return ""
        # Släpp igenom syntaktiskt giltiga entitets-ID:n för att ge specifik felnyckel vid fel domän.
        if isinstance(data, str) and valid_entity_id(data):
            return data
        return super().__call__(data)


class _NonNegativeNumberSelector(NumberSelector):
    """Nummerväljare som överlåter detaljerad värdevalidering till konfigurationsflödet."""

    def __call__(self, data: Any) -> Any:
        """Släpper igenom råvärden så att flödet kan sätta fältspecifika felnycklar.

        Parametrar:
            data: Råvärde från användarens formulärinmatning.

        Returvärde:
            Oförändrat värde för vidare validering i flödet.
        """
        if data is None or isinstance(data, (int, float, str)):
            return data
        return super().__call__(data)


def _power_entity_selector() -> EntitySelector:
    """Skapar en multiselect-väljare för noll, en eller flera effektsensorer.

    Begränsar UI-listan till sensor-domänen med enhetsklass power.

    Returvärde:
        Konfigurerad EntitySelector-instans med multiple=True.
    """
    return _DomainValidatingEntitySelector(
        EntitySelectorConfig(
            domain=POWER_ENTITY_DOMAIN,
            device_class=SensorDeviceClass.POWER,
            multiple=True,
        ),
        allow_empty=True,
        allow_multiple=True,
    )


def _entity_selector(*, allow_empty: bool = False) -> EntitySelector:
    """Skapar en entitetsväljare begränsad till sensor och input_number i UI.

    Parametrar:
        allow_empty: Om fältet får lämnas tomt eller rensas.

    Returvärde:
        Konfigurerad EntitySelector-instans.
    """
    return _DomainValidatingEntitySelector(
        EntitySelectorConfig(domain=ALLOWED_ENTITY_DOMAINS),
        allow_empty=allow_empty,
    )


def _non_negative_number_selector(unit: str) -> NumberSelector:
    """Skapar en nummerväljare i boxläge för icke-negativa talvärden.

    Parametrar:
        unit: Visningsenhet i UI (t.ex. 'kWh', 'SEK', 'W' eller 'min').

    Returvärde:
        Konfigurerad NumberSelector-instans.
    """
    return _NonNegativeNumberSelector(
        NumberSelectorConfig(
            min=0.0,
            step="any",
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _build_entity_schema(
    *, include_name: bool, include_initial_values: bool = False
) -> vol.Schema:
    """Bygger formulärschemat för nyinstallation eller ändring av alternativ.

    Parametrar:
        include_name: True för ConfigFlow (inkluderar namn), False för OptionsFlow.
        include_initial_values: True i OptionsFlow för startvärden för energi och kostnad.

    Returvärde:
        Voluptuous-schema för formuläret.
    """
    fields: dict[vol.Marker, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = TextSelector()
    fields[vol.Optional(CONF_POWER_ENTITY, default=[])] = _power_entity_selector()
    fields[vol.Required(CONF_PRICE_ENTITY)] = _entity_selector()
    fields[vol.Optional(CONF_SURCHARGE_ENTITY)] = _entity_selector(allow_empty=True)
    if include_initial_values:
        fields[
            vol.Optional(CONF_INITIAL_ENERGY_KWH, default=DEFAULT_INITIAL_ENERGY_KWH)
        ] = _non_negative_number_selector(UnitOfEnergy.KILO_WATT_HOUR)
        fields[
            vol.Optional(CONF_INITIAL_COST_SEK, default=DEFAULT_INITIAL_COST_SEK)
        ] = _non_negative_number_selector(CURRENCY_SEK)
    fields[
        vol.Optional(
            CONF_ENABLE_SESSION_TRACKER, default=DEFAULT_ENABLE_SESSION_TRACKER
        )
    ] = BooleanSelector()
    fields[
        vol.Optional(
            CONF_SESSION_START_THRESHOLD_W, default=DEFAULT_SESSION_START_THRESHOLD_W
        )
    ] = _non_negative_number_selector(UnitOfPower.WATT)
    fields[
        vol.Optional(
            CONF_SESSION_STOP_THRESHOLD_W, default=DEFAULT_SESSION_STOP_THRESHOLD_W
        )
    ] = _non_negative_number_selector(UnitOfPower.WATT)
    fields[
        vol.Optional(
            CONF_SESSION_FINISH_DELAY_MIN, default=DEFAULT_SESSION_FINISH_DELAY_MIN
        )
    ] = _non_negative_number_selector(UnitOfTime.MINUTES)
    return vol.Schema(fields)


def _validate_entity_field(
    hass: HomeAssistant,
    entity_id: str,
    *,
    allowed_domains: Sequence[str] = ALLOWED_ENTITY_DOMAINS,
) -> str | None:
    """Validerar att ett entitets-ID har tillåten domän och finns i Home Assistant.

    Parametrar:
        hass: Home Assistant-instansen.
        entity_id: Entitets-ID att kontrollera.
        allowed_domains: Tillåtna domännamn för fältet.

    Returvärde:
        Felnyckel vid ogiltig entitet, annars None.
    """
    domain = entity_id.split(".", 1)[0] if "." in entity_id else ""
    if domain not in allowed_domains:
        return ERROR_INVALID_ENTITY_DOMAIN
    # Befintliga entiteter med tillståndet unavailable/unknown har ett State-objekt och accepteras.
    if hass.states.get(entity_id) is None:
        return ERROR_ENTITY_NOT_FOUND
    return None


def _validate_entities(
    hass: HomeAssistant,
    user_input: dict[str, Any],
) -> tuple[dict[str, str], dict[str, Any]]:
    """Validerar källentiteterna och returnerar fel samt rensade värden.

    Parametrar:
        hass: Home Assistant-instansen.
        user_input: Användarens inskickade formulärdata.

    Returvärde:
        En tupel (errors, cleaned) med eventuella fältfel och rensade entiteter.
    """
    errors: dict[str, str] = {}
    cleaned: dict[str, Any] = {}

    power_entities = normalize_entity_list(user_input.get(CONF_POWER_ENTITY))
    for power_entity_id in power_entities:
        if error := _validate_entity_field(
            hass,
            power_entity_id,
            allowed_domains=(POWER_ENTITY_DOMAIN,),
        ):
            errors[CONF_POWER_ENTITY] = error
            break
    if CONF_POWER_ENTITY not in errors:
        cleaned[CONF_POWER_ENTITY] = power_entities

    price_entity = str(user_input.get(CONF_PRICE_ENTITY, "")).strip()
    if error := _validate_entity_field(hass, price_entity):
        errors[CONF_PRICE_ENTITY] = error
    else:
        cleaned[CONF_PRICE_ENTITY] = price_entity

    raw_surcharge = user_input.get(CONF_SURCHARGE_ENTITY)
    surcharge_entity = raw_surcharge.strip() if isinstance(raw_surcharge, str) else ""
    if surcharge_entity:
        if error := _validate_entity_field(hass, surcharge_entity):
            errors[CONF_SURCHARGE_ENTITY] = error
        else:
            cleaned[CONF_SURCHARGE_ENTITY] = surcharge_entity

    return errors, cleaned


def _parse_non_negative_float(raw_value: Any, default: float) -> float | None:
    """Tolkar ett formulärvärde till ett finit icke-negativt flyttal, eller None vid fel.

    Parametrar:
        raw_value: Råvärde från formuläret (None, sträng, int eller float).
        default: Standardvärde om fältet lämnats tomt.

    Returvärde:
        Finit flyttal >= 0.0, eller None om inmatningen är ogiltig.
    """
    if raw_value is None:
        return default
    if isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, str):
        stripped = raw_value.strip().replace(",", ".")
        if not stripped:
            return default
        try:
            value = float(stripped)
        except ValueError:
            return None
    elif isinstance(raw_value, (int, float)):
        value = float(raw_value)
    else:
        return None

    if not math.isfinite(value) or value < 0.0:
        return None
    return 0.0 if value == 0.0 else value


def _validate_initial_values(
    user_input: dict[str, Any],
) -> tuple[dict[str, str], dict[str, float]]:
    """Validerar startvärden för energi och kostnad exklusive moms i OptionsFlow.

    Parametrar:
        user_input: Användarens inskickade formulärdata.

    Returvärde:
        En tupel (errors, cleaned) med eventuella fältfel och flyttalsvärden.
    """
    errors: dict[str, str] = {}
    cleaned: dict[str, float] = {}

    for field, default in (
        (CONF_INITIAL_ENERGY_KWH, DEFAULT_INITIAL_ENERGY_KWH),
        (CONF_INITIAL_COST_SEK, DEFAULT_INITIAL_COST_SEK),
    ):
        parsed = _parse_non_negative_float(user_input.get(field), default)
        if parsed is None:
            errors[field] = ERROR_INVALID_INITIAL_VALUE
        else:
            cleaned[field] = parsed

    return errors, cleaned


def _validate_session_settings(
    user_input: dict[str, Any],
) -> tuple[dict[str, str], dict[str, Any]]:
    """Validerar starttröskel, avslutningströskel och väntetid för körningsspåraren.

    Säkerställer att alla tal är icke-negativa finita flyttal samt att
    avslutningströskeln inte överstiger starttröskeln.

    Parametrar:
        user_input: Användarens inskickade formulärdata.

    Returvärde:
        En tupel (errors, cleaned) med eventuella fältfel och rensade inställningar.
    """
    errors: dict[str, str] = {}
    cleaned: dict[str, Any] = {
        CONF_ENABLE_SESSION_TRACKER: bool(
            user_input.get(CONF_ENABLE_SESSION_TRACKER, DEFAULT_ENABLE_SESSION_TRACKER)
        )
    }

    for field, default in (
        (CONF_SESSION_START_THRESHOLD_W, DEFAULT_SESSION_START_THRESHOLD_W),
        (CONF_SESSION_STOP_THRESHOLD_W, DEFAULT_SESSION_STOP_THRESHOLD_W),
        (CONF_SESSION_FINISH_DELAY_MIN, DEFAULT_SESSION_FINISH_DELAY_MIN),
    ):
        parsed = _parse_non_negative_float(user_input.get(field), default)
        if parsed is None:
            errors[field] = ERROR_INVALID_SESSION_VALUE
        else:
            cleaned[field] = parsed

    # Avslutningströskeln får aldrig vara högre än starttröskeln.
    if (
        CONF_SESSION_START_THRESHOLD_W in cleaned
        and CONF_SESSION_STOP_THRESHOLD_W in cleaned
        and cleaned[CONF_SESSION_STOP_THRESHOLD_W]
        > cleaned[CONF_SESSION_START_THRESHOLD_W]
    ):
        errors[CONF_SESSION_STOP_THRESHOLD_W] = ERROR_STOP_ABOVE_START_THRESHOLD

    return errors, cleaned


def _suggested_values_from_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Filtrerar bort tomma valfria strängar inför förifyllning vid formulärfel.

    Parametrar:
        user_input: Användarens senaste formulärdata.

    Returvärde:
        Ordbok med föreslagna fältvärden (behåller numeriska nollvärden och bool).
    """
    return {
        key: value
        for key, value in user_input.items()
        if value is not None and value != ""
    }


def _current_options_with_fallback(config_entry: ConfigEntry) -> dict[str, Any]:
    """Hämtar aktuella inställningar från options med säker fallback till data.

    Om options redan har sparats utan surcharge_entity ska fältet inte falla
    tillbaka till ett gammalt värde i entry.data, eftersom användaren aktivt
    rensade påslagsentiteten. Startvärden och körningsinställningar förifylls
    med aktuellt sparat värde eller respektive standardvärde.

    Parametrar:
        config_entry: Befintlig konfigurationspost.

    Returvärde:
        Ordbok med föreslagna värden för OptionsFlow-formuläret.
    """
    options = config_entry.options
    data = config_entry.data

    # En tom lista [] i options betyder att användaren medvetet rensat effektsensorerna.
    if CONF_POWER_ENTITY in options:
        raw_power = options[CONF_POWER_ENTITY]
    else:
        raw_power = data.get(CONF_POWER_ENTITY)
    power_entities = normalize_entity_list(raw_power)
    price_entity = options.get(CONF_PRICE_ENTITY, data.get(CONF_PRICE_ENTITY))

    if CONF_SURCHARGE_ENTITY in options:
        surcharge_entity = options[CONF_SURCHARGE_ENTITY]
    elif CONF_POWER_ENTITY in options or CONF_PRICE_ENTITY in options:
        # Options har tidigare sparats utan påslagsentitet (medvetet rensad).
        surcharge_entity = None
    else:
        surcharge_entity = data.get(CONF_SURCHARGE_ENTITY)

    raw_initial_energy = options.get(
        CONF_INITIAL_ENERGY_KWH,
        data.get(CONF_INITIAL_ENERGY_KWH, DEFAULT_INITIAL_ENERGY_KWH),
    )
    raw_initial_cost = options.get(
        CONF_INITIAL_COST_SEK,
        data.get(CONF_INITIAL_COST_SEK, DEFAULT_INITIAL_COST_SEK),
    )
    raw_enable_session = options.get(
        CONF_ENABLE_SESSION_TRACKER,
        data.get(CONF_ENABLE_SESSION_TRACKER, DEFAULT_ENABLE_SESSION_TRACKER),
    )
    raw_start_threshold_w = options.get(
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
    start_threshold_w = _parse_non_negative_float(
        raw_start_threshold_w, DEFAULT_SESSION_START_THRESHOLD_W
    )
    resolved_start = (
        start_threshold_w
        if start_threshold_w is not None
        else DEFAULT_SESSION_START_THRESHOLD_W
    )
    default_stop = min(DEFAULT_SESSION_STOP_THRESHOLD_W, resolved_start)
    raw_stop_threshold_w = options.get(
        CONF_SESSION_STOP_THRESHOLD_W,
        data.get(CONF_SESSION_STOP_THRESHOLD_W, default_stop),
    )
    raw_finish_delay = options.get(
        CONF_SESSION_FINISH_DELAY_MIN,
        data.get(CONF_SESSION_FINISH_DELAY_MIN, DEFAULT_SESSION_FINISH_DELAY_MIN),
    )

    initial_energy = _parse_non_negative_float(
        raw_initial_energy, DEFAULT_INITIAL_ENERGY_KWH
    )
    initial_cost = _parse_non_negative_float(raw_initial_cost, DEFAULT_INITIAL_COST_SEK)
    stop_threshold_w = _parse_non_negative_float(raw_stop_threshold_w, default_stop)
    finish_delay = _parse_non_negative_float(
        raw_finish_delay, DEFAULT_SESSION_FINISH_DELAY_MIN
    )

    suggested: dict[str, Any] = {
        CONF_POWER_ENTITY: power_entities,
        CONF_INITIAL_ENERGY_KWH: (
            initial_energy if initial_energy is not None else DEFAULT_INITIAL_ENERGY_KWH
        ),
        CONF_INITIAL_COST_SEK: (
            initial_cost if initial_cost is not None else DEFAULT_INITIAL_COST_SEK
        ),
        CONF_ENABLE_SESSION_TRACKER: (
            raw_enable_session
            if isinstance(raw_enable_session, bool)
            else DEFAULT_ENABLE_SESSION_TRACKER
        ),
        CONF_SESSION_START_THRESHOLD_W: resolved_start,
        CONF_SESSION_STOP_THRESHOLD_W: (
            stop_threshold_w if stop_threshold_w is not None else default_stop
        ),
        CONF_SESSION_FINISH_DELAY_MIN: (
            finish_delay
            if finish_delay is not None
            else DEFAULT_SESSION_FINISH_DELAY_MIN
        ),
    }
    if price_entity:
        suggested[CONF_PRICE_ENTITY] = price_entity
    if surcharge_entity:
        suggested[CONF_SURCHARGE_ENTITY] = surcharge_entity
    return suggested


class PowerCostTrackerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Hanterar nykonfiguration av Power Cost Tracker i Home Assistants UI."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> PowerCostTrackerOptionsFlow:
        """Skapar och returnerar hanteraren för OptionsFlow.

        Parametrar:
            config_entry: Konfigurationsposten som ska redigeras.

        Returvärde:
            Instans av PowerCostTrackerOptionsFlow.
        """
        return PowerCostTrackerOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Hanterar det inledande konfigurationssteget för användaren.

        Parametrar:
            user_input: Inskickade värden från formuläret, eller None vid första visning.

        Returvärde:
            Formulärresultat vid visning/fel eller skapad ConfigEntry vid giltig indata.
        """
        errors: dict[str, str] = {}
        base_schema = _build_entity_schema(
            include_name=True, include_initial_values=False
        )

        if user_input is not None:
            name = str(user_input.get(CONF_NAME, "")).strip()
            if not name:
                errors[CONF_NAME] = ERROR_INVALID_NAME

            entity_errors, cleaned_entities = _validate_entities(self.hass, user_input)
            session_errors, cleaned_session = _validate_session_settings(user_input)
            errors.update(entity_errors)
            errors.update(session_errors)

            if not errors:
                entry_data: dict[str, Any] = {
                    CONF_NAME: name,
                    **cleaned_entities,
                    **cleaned_session,
                }
                return self.async_create_entry(title=name, data=entry_data)

            data_schema = self.add_suggested_values_to_schema(
                base_schema, _suggested_values_from_input(user_input)
            )
        else:
            data_schema = base_schema

        return self.async_show_form(
            step_id="user",
            data_schema=data_schema,
            errors=errors,
        )


class PowerCostTrackerOptionsFlow(OptionsFlow):
    """Hanterar byte av källentiteter, startvärden och körningsspårare i efterhand."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visar och validerar formuläret för källentiteter, startvärden och körningar.

        Parametrar:
            user_input: Inskickade nya inställningar, eller None vid första visning.

        Returvärde:
            Formulärresultat eller sparade alternativ i entry.options.
        """
        errors: dict[str, str] = {}
        base_schema = _build_entity_schema(
            include_name=False, include_initial_values=True
        )

        if user_input is not None:
            entity_errors, cleaned_entities = _validate_entities(self.hass, user_input)
            initial_errors, cleaned_initials = _validate_initial_values(user_input)
            session_errors, cleaned_session = _validate_session_settings(user_input)
            errors.update(entity_errors)
            errors.update(initial_errors)
            errors.update(session_errors)

            if not errors:
                return self.async_create_entry(
                    data={**cleaned_entities, **cleaned_initials, **cleaned_session}
                )

            suggested = _suggested_values_from_input(user_input)
        else:
            suggested = _current_options_with_fallback(self.config_entry)

        data_schema = self.add_suggested_values_to_schema(base_schema, suggested)
        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
        )

# Version: 2026-12-05 - ConfigFlow och OptionsFlow för Power Cost Tracker
"""Konfigurationsflöde (ConfigFlow och OptionsFlow) för Power Cost Tracker."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import probatio as vol
else:
    import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
)

from .const import (
    ALLOWED_ENTITY_DOMAINS,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SURCHARGE_ENTITY,
    DOMAIN,
    ERROR_ENTITY_NOT_FOUND,
    ERROR_INVALID_ENTITY_DOMAIN,
    ERROR_INVALID_NAME,
)


class _DomainValidatingEntitySelector(EntitySelector):
    """Entitetsväljare som överlåter domänkontroll till flödets egen validering.

    Genom att släppa igenom giltiga entitets-ID:n och tomma valfria strängar
    kan flödet returnera de exakta felnycklar som specifikationen kräver.
    """

    def __init__(
        self,
        config: EntitySelectorConfig | None = None,
        *,
        allow_empty: bool = False,
    ) -> None:
        """Initierar entitetsväljaren med valfritt stöd för tomt fält.

        Parametrar:
            config: Selektorkonfiguration för tillåtna domäner i gränssnittet.
            allow_empty: Om True accepteras None eller tom sträng för valfria fält.
        """
        super().__init__(config)
        self._allow_empty = allow_empty

    def __call__(self, data: Any) -> str | list[str]:
        """Validerar selektorns indata och delegerar domänkontroll till flödet.

        Parametrar:
            data: Rådata från användarens formulärinmatning.

        Returvärde:
            Rensad sträng eller validerat entitets-ID.
        """
        # Tillåt rensat/tomt valfritt fält så att användaren kan ta bort påslagsentitet.
        if self._allow_empty and (
            data is None or (isinstance(data, str) and not data.strip())
        ):
            return ""
        # Släpp igenom syntaktiskt giltiga entitets-ID:n för att ge specifik felnyckel vid fel domän.
        if isinstance(data, str) and valid_entity_id(data):
            return data
        return super().__call__(data)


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


def _build_entity_schema(*, include_name: bool) -> vol.Schema:
    """Bygger formulärschemat för nyinstallation eller ändring av alternativ.

    Parametrar:
        include_name: True för ConfigFlow (inkluderar namn), False för OptionsFlow.

    Returvärde:
        Voluptuous-schema för formuläret.
    """
    fields: dict[vol.Marker, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = TextSelector()
    fields[vol.Required(CONF_POWER_ENTITY)] = _entity_selector()
    fields[vol.Required(CONF_PRICE_ENTITY)] = _entity_selector()
    fields[vol.Optional(CONF_SURCHARGE_ENTITY)] = _entity_selector(allow_empty=True)
    return vol.Schema(fields)


def _validate_entity_field(hass: HomeAssistant, entity_id: str) -> str | None:
    """Validerar att ett entitets-ID har tillåten domän och finns i Home Assistant.

    Parametrar:
        hass: Home Assistant-instansen.
        entity_id: Entitets-ID att kontrollera.

    Returvärde:
        Felnyckel vid ogiltig entitet, annars None.
    """
    domain = entity_id.split(".", 1)[0] if "." in entity_id else ""
    if domain not in ALLOWED_ENTITY_DOMAINS:
        return ERROR_INVALID_ENTITY_DOMAIN
    # Befintliga entiteter med tillståndet unavailable/unknown har ett State-objekt och accepteras.
    if hass.states.get(entity_id) is None:
        return ERROR_ENTITY_NOT_FOUND
    return None


def _validate_entities(
    hass: HomeAssistant,
    user_input: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    """Validerar källentiteterna och returnerar fel samt rensade värden.

    Parametrar:
        hass: Home Assistant-instansen.
        user_input: Användarens inskickade formulärdata.

    Returvärde:
        En tupel (errors, cleaned) med eventuella fältfel och trimmade entitets-ID:n.
    """
    errors: dict[str, str] = {}
    cleaned: dict[str, str] = {}

    for field in (CONF_POWER_ENTITY, CONF_PRICE_ENTITY):
        entity_id = str(user_input.get(field, "")).strip()
        if error := _validate_entity_field(hass, entity_id):
            errors[field] = error
        else:
            cleaned[field] = entity_id

    raw_surcharge = user_input.get(CONF_SURCHARGE_ENTITY)
    surcharge_entity = raw_surcharge.strip() if isinstance(raw_surcharge, str) else ""
    if surcharge_entity:
        if error := _validate_entity_field(hass, surcharge_entity):
            errors[CONF_SURCHARGE_ENTITY] = error
        else:
            cleaned[CONF_SURCHARGE_ENTITY] = surcharge_entity

    return errors, cleaned


def _suggested_values_from_input(user_input: dict[str, Any]) -> dict[str, Any]:
    """Filtrerar bort tomma valfria fält inför förifyllning vid formulärfel.

    Parametrar:
        user_input: Användarens senaste formulärdata.

    Returvärde:
        Ordbok med icke-tomma föreslagna fältvärden.
    """
    return {
        key: value
        for key, value in user_input.items()
        if value is not None and value != ""
    }


def _current_options_with_fallback(config_entry: ConfigEntry) -> dict[str, Any]:
    """Hämtar aktuella entitetsval från options med säker fallback till data.

    Om options redan har sparats utan surcharge_entity ska fältet inte falla
    tillbaka till ett gammalt värde i entry.data, eftersom användaren aktivt
    rensade påslagsentiteten.

    Parametrar:
        config_entry: Befintlig konfigurationspost.

    Returvärde:
        Ordbok med föreslagna värden för OptionsFlow-formuläret.
    """
    options = config_entry.options
    data = config_entry.data

    power_entity = options.get(CONF_POWER_ENTITY, data.get(CONF_POWER_ENTITY))
    price_entity = options.get(CONF_PRICE_ENTITY, data.get(CONF_PRICE_ENTITY))

    if CONF_SURCHARGE_ENTITY in options:
        surcharge_entity = options[CONF_SURCHARGE_ENTITY]
    elif CONF_POWER_ENTITY in options or CONF_PRICE_ENTITY in options:
        # Options har tidigare sparats utan påslagsentitet (medvetet rensad).
        surcharge_entity = None
    else:
        surcharge_entity = data.get(CONF_SURCHARGE_ENTITY)

    suggested: dict[str, Any] = {}
    if power_entity:
        suggested[CONF_POWER_ENTITY] = power_entity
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
        base_schema = _build_entity_schema(include_name=True)

        if user_input is not None:
            name = str(user_input.get(CONF_NAME, "")).strip()
            if not name:
                errors[CONF_NAME] = ERROR_INVALID_NAME

            entity_errors, cleaned_entities = _validate_entities(self.hass, user_input)
            errors.update(entity_errors)

            if not errors:
                entry_data: dict[str, Any] = {
                    CONF_NAME: name,
                    **cleaned_entities,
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
    """Hanterar byte av källentiteter i efterhand utan att nollställa räknare."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visar och validerar formuläret för ändring av källentiteter.

        Parametrar:
            user_input: Inskickade nya inställningar, eller None vid första visning.

        Returvärde:
            Formulärresultat eller sparade alternativ i entry.options.
        """
        errors: dict[str, str] = {}
        base_schema = _build_entity_schema(include_name=False)

        if user_input is not None:
            errors, cleaned_entities = _validate_entities(self.hass, user_input)
            if not errors:
                return self.async_create_entry(data=cleaned_entities)

            suggested = _suggested_values_from_input(user_input)
        else:
            suggested = _current_options_with_fallback(self.config_entry)

        data_schema = self.add_suggested_values_to_schema(base_schema, suggested)
        return self.async_show_form(
            step_id="init",
            data_schema=data_schema,
            errors=errors,
        )

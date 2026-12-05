# Version: 2026-12-05 - ConfigFlow och OptionsFlow för Power Cost Tracker
"""Config flow for Power Cost Tracker integration."""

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
    """Entity selector that defers domain and empty-optional checks to flow validation."""

    def __init__(
        self,
        config: EntitySelectorConfig | None = None,
        *,
        allow_empty: bool = False,
    ) -> None:
        """Initialize the selector."""
        super().__init__(config)
        self._allow_empty = allow_empty

    def __call__(self, data: Any) -> str | list[str]:
        """Allow empty optional values and any valid entity ID for custom error keys."""
        if self._allow_empty and (
            data is None or (isinstance(data, str) and not data.strip())
        ):
            return ""
        if isinstance(data, str) and valid_entity_id(data):
            return data
        return super().__call__(data)


def _entity_selector(*, allow_empty: bool = False) -> EntitySelector:
    """Create an entity selector restricted to sensor and input_number in the UI."""
    return _DomainValidatingEntitySelector(
        EntitySelectorConfig(domain=ALLOWED_ENTITY_DOMAINS),
        allow_empty=allow_empty,
    )


def _build_entity_schema(*, include_name: bool) -> vol.Schema:
    """Build the form schema for user setup or options."""
    fields: dict[vol.Marker, Any] = {}
    if include_name:
        fields[vol.Required(CONF_NAME)] = TextSelector()
    fields[vol.Required(CONF_POWER_ENTITY)] = _entity_selector()
    fields[vol.Required(CONF_PRICE_ENTITY)] = _entity_selector()
    fields[vol.Optional(CONF_SURCHARGE_ENTITY)] = _entity_selector(allow_empty=True)
    return vol.Schema(fields)


def _validate_entity_field(hass: HomeAssistant, entity_id: str) -> str | None:
    """Validate an entity ID for allowed domain and presence in Home Assistant."""
    domain = entity_id.split(".", 1)[0] if "." in entity_id else ""
    if domain not in ALLOWED_ENTITY_DOMAINS:
        return ERROR_INVALID_ENTITY_DOMAIN
    if hass.states.get(entity_id) is None:
        return ERROR_ENTITY_NOT_FOUND
    return None


def _validate_entities(
    hass: HomeAssistant,
    user_input: dict[str, Any],
) -> tuple[dict[str, str], dict[str, str]]:
    """Validate entity fields and return (errors, cleaned_entity_values)."""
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
    """Return suggested values without empty optional strings."""
    return {
        key: value
        for key, value in user_input.items()
        if value is not None and value != ""
    }


def _current_options_with_fallback(config_entry: ConfigEntry) -> dict[str, Any]:
    """Resolve current entity settings from options with fallback to initial data."""
    options = config_entry.options
    data = config_entry.data

    power_entity = options.get(CONF_POWER_ENTITY, data.get(CONF_POWER_ENTITY))
    price_entity = options.get(CONF_PRICE_ENTITY, data.get(CONF_PRICE_ENTITY))

    if CONF_SURCHARGE_ENTITY in options:
        surcharge_entity = options[CONF_SURCHARGE_ENTITY]
    elif CONF_POWER_ENTITY in options or CONF_PRICE_ENTITY in options:
        # Options were previously saved without surcharge_entity (explicitly cleared).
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
    """Handle a config flow for Power Cost Tracker."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> PowerCostTrackerOptionsFlow:
        """Return the options flow handler."""
        return PowerCostTrackerOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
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
    """Handle options flow for Power Cost Tracker."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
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

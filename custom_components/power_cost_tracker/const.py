# Version: 2026-12-05 - Konstanter och standardvärden för Power Cost Tracker
"""Konstanter och standardvärden för integrationen Power Cost Tracker."""

from __future__ import annotations

from typing import Final

from homeassistant.const import CONF_NAME as HA_CONF_NAME
from homeassistant.const import Platform

DOMAIN: Final = "power_cost_tracker"
PLATFORMS: Final[list[Platform]] = [Platform.SENSOR, Platform.BUTTON]

CONF_NAME: Final = HA_CONF_NAME
CONF_POWER_ENTITY: Final = "power_entity"
CONF_PRICE_ENTITY: Final = "price_entity"
CONF_SURCHARGE_ENTITY: Final = "surcharge_entity"
CONF_INITIAL_ENERGY_KWH: Final = "initial_energy_kwh"
CONF_INITIAL_COST_SEK: Final = "initial_cost_sek"

POWER_ENTITY_DOMAIN: Final = "sensor"
ALLOWED_ENTITY_DOMAINS: Final[list[str]] = ["sensor", "input_number"]

HEARTBEAT_INTERVAL_SECONDS: Final = 60
VAT_MULTIPLIER: Final = 1.25
SERVICE_RESET: Final = "reset"

MANUFACTURER: Final = "Power Cost Tracker"
MODEL: Final = "Virtual Energy & Cost Meter"

CURRENCY_SEK: Final = "SEK"
DEFAULT_SURCHARGE_SEK_PER_KWH: Final = 0.0
DEFAULT_INITIAL_ENERGY_KWH: Final = 0.0
DEFAULT_INITIAL_COST_SEK: Final = 0.0

PRECISION_COST: Final = 2
PRECISION_ENERGY: Final = 3
PRECISION_POWER: Final = 3

ATTR_COST_RATE_SEK_PER_HOUR: Final = "cost_rate_sek_per_hour"
ATTR_LAST_RESET: Final = "last_reset"
ATTR_POWER_KW: Final = "power_kw"
ATTR_TOTAL_PRICE_SEK_PER_KWH: Final = "total_price_sek_per_kwh"

ERROR_INVALID_NAME: Final = "invalid_name"
ERROR_ENTITY_NOT_FOUND: Final = "entity_not_found"
ERROR_INVALID_ENTITY_DOMAIN: Final = "invalid_entity_domain"
ERROR_INVALID_INITIAL_VALUE: Final = "invalid_initial_value"

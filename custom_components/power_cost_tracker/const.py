# Version: 2026-12-06 - Konstanter med separat start- och avslutningströskel för körningsspåraren
"""Konstanter och standardvärden för integrationen Power Cost Tracker."""

from __future__ import annotations

from typing import Final

from homeassistant.const import CONF_NAME as HA_CONF_NAME
from homeassistant.const import Platform

DOMAIN: Final = "power_cost_tracker"
PLATFORMS: Final[list[Platform]] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
]

CONF_NAME: Final = HA_CONF_NAME
CONF_POWER_ENTITY: Final = "power_entity"
CONF_PRICE_ENTITY: Final = "price_entity"
CONF_SURCHARGE_ENTITY: Final = "surcharge_entity"
CONF_INITIAL_ENERGY_KWH: Final = "initial_energy_kwh"
CONF_INITIAL_COST_SEK: Final = "initial_cost_sek"
CONF_ENABLE_SESSION_TRACKER: Final = "enable_session_tracker"
CONF_SESSION_START_THRESHOLD_W: Final = "session_start_threshold_w"
CONF_SESSION_STOP_THRESHOLD_W: Final = "session_stop_threshold_w"
CONF_SESSION_FINISH_DELAY_MIN: Final = "session_finish_delay_minutes"
LEGACY_CONF_SESSION_THRESHOLD_W: Final = "session_threshold_w"

POWER_ENTITY_DOMAIN: Final = "sensor"
ALLOWED_ENTITY_DOMAINS: Final[list[str]] = ["sensor", "input_number"]

HEARTBEAT_INTERVAL_SECONDS: Final = 60
VAT_MULTIPLIER: Final = 1.25
SERVICE_RESET: Final = "reset"

EVENT_SESSION_STARTED: Final = "power_cost_tracker_session_started"
EVENT_SESSION_FINISHED: Final = "power_cost_tracker_session_finished"

MANUFACTURER: Final = "Power Cost Tracker"
MODEL: Final = "Virtual Energy & Cost Meter"

CURRENCY_SEK: Final = "SEK"
UNIT_SEK_PER_HOUR: Final = "SEK/h"
DEFAULT_SURCHARGE_SEK_PER_KWH: Final = 0.0
DEFAULT_INITIAL_ENERGY_KWH: Final = 0.0
DEFAULT_INITIAL_COST_SEK: Final = 0.0
DEFAULT_ENABLE_SESSION_TRACKER: Final = False
DEFAULT_SESSION_START_THRESHOLD_W: Final = 10.0
DEFAULT_SESSION_STOP_THRESHOLD_W: Final = 5.0
DEFAULT_SESSION_FINISH_DELAY_MIN: Final = 3.0

PRECISION_COST: Final = 2
PRECISION_ENERGY: Final = 3
PRECISION_POWER: Final = 3
PRECISION_DURATION: Final = 0

ATTR_COST_RATE_SEK_PER_HOUR: Final = "cost_rate_sek_per_hour"
ATTR_DURATION_MINUTES: Final = "duration_minutes"
ATTR_LAST_RESET: Final = "last_reset"
ATTR_POWER_KW: Final = "power_kw"
ATTR_SESSION_ACTIVE: Final = "session_active"
ATTR_SESSION_COST_EXCL_VAT_SEK: Final = "session_cost_excl_vat_sek"
ATTR_SESSION_FINISH_DELAY_MIN: Final = "session_finish_delay_minutes"
ATTR_SESSION_FINISHED_AT: Final = "session_finished_at"
ATTR_SESSION_START_THRESHOLD_W: Final = "session_start_threshold_w"
ATTR_SESSION_STARTED_AT: Final = "session_started_at"
ATTR_SESSION_STOP_THRESHOLD_W: Final = "session_stop_threshold_w"
ATTR_TOTAL_PRICE_INCL_VAT_SEK_PER_KWH: Final = "total_price_incl_vat_sek_per_kwh"
ATTR_TOTAL_PRICE_SEK_PER_KWH: Final = "total_price_sek_per_kwh"
ATTR_WAITING_FOR_FINISH: Final = "waiting_for_finish"

ERROR_INVALID_NAME: Final = "invalid_name"
ERROR_ENTITY_NOT_FOUND: Final = "entity_not_found"
ERROR_INVALID_ENTITY_DOMAIN: Final = "invalid_entity_domain"
ERROR_INVALID_INITIAL_VALUE: Final = "invalid_initial_value"
ERROR_INVALID_SESSION_VALUE: Final = "invalid_session_value"
ERROR_STOP_ABOVE_START_THRESHOLD: Final = "stop_above_start_threshold"

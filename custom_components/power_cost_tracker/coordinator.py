# Version: 2026-12-05 - Beräkningsmotor för Power Cost Tracker
"""Calculation coordinator for Power Cost Tracker."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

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
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SURCHARGE_ENTITY,
    DEFAULT_SURCHARGE_SEK_PER_KWH,
    HEARTBEAT_INTERVAL_SECONDS,
)

if TYPE_CHECKING:
    from homeassistant.core import State

_LOGGER = logging.getLogger(__name__)


def resolve_source_entities(entry: ConfigEntry) -> tuple[str, str, str | None]:
    """Resolve configured source entity IDs from options with fallback to data."""
    options = entry.options
    data = entry.data

    power_entity = str(options.get(CONF_POWER_ENTITY) or data[CONF_POWER_ENTITY])
    price_entity = str(options.get(CONF_PRICE_ENTITY) or data[CONF_PRICE_ENTITY])

    if CONF_SURCHARGE_ENTITY in options:
        raw_surcharge = options[CONF_SURCHARGE_ENTITY]
    elif CONF_POWER_ENTITY in options or CONF_PRICE_ENTITY in options:
        # Options were saved without surcharge_entity (explicitly cleared).
        raw_surcharge = None
    else:
        raw_surcharge = data.get(CONF_SURCHARGE_ENTITY)

    surcharge_entity = (
        raw_surcharge.strip()
        if isinstance(raw_surcharge, str) and raw_surcharge.strip()
        else None
    )
    return power_entity, price_entity, surcharge_entity


def _parse_finite_float(raw_value: str | None) -> float | None:
    """Parse a state string into a finite float, or return None if invalid."""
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
    return 0.0 if value == 0.0 else value


def _normalize_power_to_kw(state: State | None, entity_id: str) -> float | None:
    """Read and normalize a power state to kW."""
    if state is None:
        return None
    value = _parse_finite_float(state.state)
    if value is None:
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit is None or (isinstance(unit, str) and not unit.strip()):
        normalized = value / 1000.0
        return 0.0 if normalized == 0.0 else normalized

    if isinstance(unit, str):
        unit_lower = unit.strip().lower()
        if unit_lower == "w":
            normalized = value / 1000.0
            return 0.0 if normalized == 0.0 else normalized
        if unit_lower == "kw":
            return value

    _LOGGER.warning(
        "Unsupported power unit '%s' for entity %s; pausing integration",
        unit,
        entity_id,
    )
    return None


def _normalize_price_to_sek_per_kwh(state: State | None) -> float | None:
    """Read and normalize a price or surcharge state to SEK/kWh."""
    if state is None:
        return None
    value = _parse_finite_float(state.state)
    if value is None:
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if isinstance(unit, str):
        unit_lower = unit.strip().lower()
        if "öre" in unit_lower or "ore" in unit_lower or "c/" in unit_lower:
            normalized = value / 100.0
            return 0.0 if normalized == 0.0 else normalized

    return value


class PowerCostTrackerCoordinator:
    """Coordinator calculating accumulated energy (kWh) and cost (SEK)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the calculation coordinator for a config entry."""
        self.hass = hass
        self.entry = entry
        (
            self.power_entity,
            self.price_entity,
            self.surcharge_entity,
        ) = resolve_source_entities(entry)

        self.last_valid_power_kw: float | None = None
        self.last_valid_total_price: float | None = None
        self.last_update: datetime | None = None
        self.total_energy_kwh: float = 0.0
        self.total_cost_sek: float = 0.0
        self.last_reset: datetime = dt_util.utcnow()

        self._listeners: list[Callable[[], None]] = []
        self._unsub_callbacks: list[Callable[[], None]] = []
        self._started: bool = False

    @property
    def power_kw(self) -> float | None:
        """Return current normalized power in kW, or None when paused."""
        return self.last_valid_power_kw

    @property
    def total_price_sek_per_kwh(self) -> float | None:
        """Return current total price in SEK/kWh, or None when paused."""
        return self.last_valid_total_price

    @property
    def cost_rate_sek_per_hour(self) -> float | None:
        """Return current cost rate in SEK/h, or None when paused."""
        if self.last_valid_power_kw is None or self.last_valid_total_price is None:
            return None
        rate = self.last_valid_power_kw * self.last_valid_total_price
        return 0.0 if rate == 0.0 else rate

    @callback
    def async_add_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Register a listener callback to be notified when state changes."""
        self._listeners.append(update_callback)

        @callback
        def _remove_listener() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _remove_listener

    @callback
    def _notify_listeners(self) -> None:
        """Notify all registered entity listeners."""
        for listener in list(self._listeners):
            listener()

    @callback
    def restore_cost(
        self, total_cost_sek: float, last_reset: datetime | None = None
    ) -> None:
        """Restore accumulated cost and optionally last_reset from RestoreSensor."""
        if math.isfinite(total_cost_sek):
            self.total_cost_sek = total_cost_sek
        if last_reset is not None:
            self.last_reset = dt_util.as_utc(last_reset)

    @callback
    def restore_energy(
        self, total_energy_kwh: float, last_reset: datetime | None = None
    ) -> None:
        """Restore accumulated energy and optionally last_reset from RestoreSensor."""
        if math.isfinite(total_energy_kwh):
            self.total_energy_kwh = total_energy_kwh
        if last_reset is not None:
            self.last_reset = dt_util.as_utc(last_reset)

    @callback
    def async_start(self) -> None:
        """Perform initial synchronous read and register state and timer listeners."""
        if self._started:
            return

        self.async_refresh_sources()

        tracked_entities = [self.power_entity, self.price_entity]
        if self.surcharge_entity is not None:
            tracked_entities.append(self.surcharge_entity)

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
        """Unsubscribe all source listeners and heartbeat timers."""
        while self._unsub_callbacks:
            unsub = self._unsub_callbacks.pop()
            unsub()
        self._started = False

    @callback
    def async_refresh_sources(self, now: datetime | None = None) -> None:
        """Read current source states without integrating prior downtime."""
        current_time = dt_util.as_utc(now) if now is not None else dt_util.utcnow()
        power_kw, total_price = self._read_sources()
        self.last_valid_power_kw = power_kw
        self.last_valid_total_price = total_price
        self.last_update = current_time
        self._notify_listeners()

    @callback
    def _read_sources(self) -> tuple[float | None, float | None]:
        """Read and normalize all configured source entities."""
        power_kw = _normalize_power_to_kw(
            self.hass.states.get(self.power_entity),
            self.power_entity,
        )
        price_sek = _normalize_price_to_sek_per_kwh(
            self.hass.states.get(self.price_entity)
        )
        if self.surcharge_entity is not None:
            surcharge_sek = _normalize_price_to_sek_per_kwh(
                self.hass.states.get(self.surcharge_entity)
            )
        else:
            surcharge_sek = DEFAULT_SURCHARGE_SEK_PER_KWH

        if power_kw is None or price_sek is None or surcharge_sek is None:
            return None, None

        total_price = price_sek + surcharge_sek
        if not math.isfinite(total_price):
            return None, None
        return power_kw, (0.0 if total_price == 0.0 else total_price)

    @callback
    def _integrate_until(self, current_time: datetime) -> None:
        """Integrate energy and cost from last_update to current_time using left Riemann sum."""
        if (
            self.last_valid_power_kw is not None
            and self.last_valid_total_price is not None
            and self.last_update is not None
        ):
            dt_seconds = (current_time - self.last_update).total_seconds()
            if dt_seconds > 0:
                delta_energy = self.last_valid_power_kw * (dt_seconds / 3600.0)
                delta_cost = delta_energy * self.last_valid_total_price
                self.total_energy_kwh += delta_energy
                self.total_cost_sek += delta_cost

    @callback
    def _process_update(
        self, now: datetime | None = None, *, is_heartbeat: bool = False
    ) -> None:
        """Integrate the elapsed interval, read new source values, and notify entities."""
        current_time = dt_util.as_utc(now) if now is not None else dt_util.utcnow()

        self._integrate_until(current_time)

        prev_power_kw = self.last_valid_power_kw
        prev_total_price = self.last_valid_total_price
        new_power_kw, new_total_price = self._read_sources()
        self.last_update = current_time

        if new_power_kw is None or new_total_price is None:
            was_valid = prev_power_kw is not None or prev_total_price is not None
            self.last_valid_power_kw = None
            self.last_valid_total_price = None
            if was_valid:
                self._notify_listeners()
            return

        self.last_valid_power_kw = new_power_kw
        self.last_valid_total_price = new_total_price

        # Skip redundant state writes when power remains 0.0 W and values are unchanged.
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
        """Handle a state change event on one of the tracked source entities."""
        self._process_update(now=dt_util.utcnow(), is_heartbeat=False)

    @callback
    def _handle_heartbeat(self, now: datetime) -> None:
        """Handle the periodic 60-second heartbeat update."""
        self._process_update(now=now, is_heartbeat=True)

    async def async_reset(self) -> None:
        """Finalize current interval and reset accumulated energy and cost to zero."""
        now = dt_util.utcnow()
        self._integrate_until(now)

        new_power_kw, new_total_price = self._read_sources()
        self.last_valid_power_kw = new_power_kw
        self.last_valid_total_price = new_total_price
        self.total_energy_kwh = 0.0
        self.total_cost_sek = 0.0
        self.last_reset = now
        self.last_update = now
        self._notify_listeners()

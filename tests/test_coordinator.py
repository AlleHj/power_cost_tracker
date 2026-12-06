# Version: 2026-12-05 - Enhetstester för beräkningsmotor och livscykel (Task 3, 8 / AC-5..AC-17)
"""Tests for Power Cost Tracker coordinator and integration lifecycle."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.power_cost_tracker.const import (
    CONF_ENABLE_SESSION_TRACKER,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE_ENTITY,
    CONF_SESSION_FINISH_DELAY_MIN,
    CONF_SESSION_START_THRESHOLD_W,
    CONF_SESSION_STOP_THRESHOLD_W,
    CONF_SURCHARGE_ENTITY,
    DOMAIN,
    EVENT_SESSION_FINISHED,
    EVENT_SESSION_STARTED,
    SERVICE_RESET,
)
from custom_components.power_cost_tracker.coordinator import (
    PowerCostTrackerCoordinator,
    normalize_entity_list,
    resolve_source_entities,
)
from tests.ha_compat import (
    MockConfigEntry,
    async_fire_time_changed_exact,
)


def _set_sources(
    hass: HomeAssistant,
    *,
    power: str = "1500",
    power_unit: str | None = "W",
    price: str = "1.20",
    price_unit: str | None = "SEK/kWh",
    surcharge: str | None = "0.30",
    surcharge_unit: str | None = "SEK/kWh",
) -> None:
    """Set default source entity states in Home Assistant."""
    power_attrs = {"unit_of_measurement": power_unit} if power_unit is not None else {}
    price_attrs = {"unit_of_measurement": price_unit} if price_unit is not None else {}
    hass.states.async_set("sensor.test_power", power, power_attrs)
    hass.states.async_set("sensor.test_price", price, price_attrs)
    if surcharge is not None:
        surcharge_attrs = (
            {"unit_of_measurement": surcharge_unit}
            if surcharge_unit is not None
            else {}
        )
        hass.states.async_set("sensor.test_surcharge", surcharge, surcharge_attrs)


def _create_entry(
    *,
    with_surcharge: bool = True,
    power_entities: list[str] | str | None = None,
    options: dict[str, Any] | None = None,
) -> MockConfigEntry:
    """Create a MockConfigEntry for power_cost_tracker."""
    data: dict[str, Any] = {
        CONF_NAME: "Testmätare",
        CONF_POWER_ENTITY: (
            ["sensor.test_power"] if power_entities is None else power_entities
        ),
        CONF_PRICE_ENTITY: "sensor.test_price",
    }
    if with_surcharge:
        data[CONF_SURCHARGE_ENTITY] = "sensor.test_surcharge"
    return MockConfigEntry(
        domain=DOMAIN,
        title="Testmätare",
        data=data,
        options=options or {},
    )


async def _setup_entry(
    hass: HomeAssistant, entry: MockConfigEntry
) -> PowerCostTrackerCoordinator:
    """Add entry to hass, set it up, and return its typed runtime_data coordinator."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert isinstance(entry.runtime_data, PowerCostTrackerCoordinator)
    return entry.runtime_data


async def test_setup_initializes_runtime_data_and_skips_downtime_jump(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify runtime_data setup, initial read without prior integration, and idempotency."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1500", price="1.20", surcharge="0.30")
    entry = _create_entry()

    coordinator = await _setup_entry(hass, entry)

    assert coordinator.power_kw == pytest.approx(1.5)
    assert coordinator.total_price_sek_per_kwh == pytest.approx(1.5)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(2.25)
    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0
    assert coordinator.last_update == datetime(2026, 12, 5, 10, 0, 0, tzinfo=UTC)

    # Calling async_start() again must not duplicate listeners or timers.
    unsub_count = len(coordinator._unsub_callbacks)
    coordinator.async_start()
    assert len(coordinator._unsub_callbacks) == unsub_count


async def test_left_riemann_integration_on_power_price_and_surcharge_changes(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-5 left Riemann sum across power, price, and surcharge transitions."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1500", price="1.20", surcharge="0.30")
    entry = _create_entry()
    coordinator = await _setup_entry(hass, entry)

    notifications = 0

    def _on_update() -> None:
        nonlocal notifications
        notifications += 1

    remove_listener = coordinator.async_add_listener(_on_update)

    # +15 s at 1.5 kW, 1.50 SEK/kWh -> power changes to 600 W
    freezer.tick(timedelta(seconds=15))
    hass.states.async_set("sensor.test_power", "600", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    e1 = 1.5 * (15.0 / 3600.0)
    c1 = e1 * 1.50
    assert coordinator.total_energy_kwh == pytest.approx(e1)
    assert coordinator.total_cost_sek == pytest.approx(c1)
    assert coordinator.power_kw == pytest.approx(0.6)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(0.90)
    assert notifications == 1

    # +15 s at 0.6 kW, 1.50 SEK/kWh -> price changes to 2.00 SEK/kWh (total elapsed: 30 s < 60 s)
    freezer.tick(timedelta(seconds=15))
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()

    e2 = e1 + 0.6 * (15.0 / 3600.0)
    c2 = c1 + (0.6 * (15.0 / 3600.0)) * 1.50
    assert coordinator.total_energy_kwh == pytest.approx(e2)
    assert coordinator.total_cost_sek == pytest.approx(c2)
    assert coordinator.total_price_sek_per_kwh == pytest.approx(2.30)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(1.38)
    assert notifications == 2

    # +20 s at 0.6 kW, 2.30 SEK/kWh -> surcharge changes to 0.50 SEK/kWh (total elapsed: 50 s < 60 s)
    freezer.tick(timedelta(seconds=20))
    hass.states.async_set(
        "sensor.test_surcharge", "0.50", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()

    e3 = e2 + 0.6 * (20.0 / 3600.0)
    c3 = c2 + (0.6 * (20.0 / 3600.0)) * 2.30
    assert coordinator.total_energy_kwh == pytest.approx(e3)
    assert coordinator.total_cost_sek == pytest.approx(c3)
    assert coordinator.total_price_sek_per_kwh == pytest.approx(2.50)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(1.50)
    assert notifications == 3

    # Removing listener stops callbacks (and repeated removal is a no-op).
    remove_listener()
    remove_listener()

    freezer.tick(timedelta(seconds=5))
    hass.states.async_set("sensor.test_power", "1234", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_energy = e3 + 0.6 * (5.0 / 3600.0)
    expected_cost = c3 + (0.6 * (5.0 / 3600.0)) * 2.50
    assert coordinator.total_energy_kwh == expected_energy
    assert coordinator.total_cost_sek == expected_cost
    assert notifications == 3


async def test_float_precision_retained_without_intermediate_rounding(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-5 full internal float precision without rounding between intervals."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="333", price="1.111", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    expected_energy = 0.0
    expected_cost = 0.0
    for step_power, step_price in (
        ("333", "1.111"),
        ("777", "2.222"),
        ("111", "0.333"),
    ):
        prev_power_kw = coordinator.power_kw
        prev_price = coordinator.total_price_sek_per_kwh
        assert prev_power_kw is not None and prev_price is not None

        freezer.tick(timedelta(seconds=7))
        delta_e = prev_power_kw * (7.0 / 3600.0)
        expected_energy += delta_e
        expected_cost += delta_e * prev_price

        hass.states.async_set(
            "sensor.test_power", step_power, {"unit_of_measurement": "W"}
        )
        hass.states.async_set(
            "sensor.test_price", step_price, {"unit_of_measurement": "SEK/kWh"}
        )
        await hass.async_block_till_done()

    # Second set above runs two separate updates at identical timestamp (dt=0 for price update)
    assert coordinator.total_energy_kwh == pytest.approx(expected_energy, rel=1e-12)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost, rel=1e-12)


async def test_heartbeat_updates_when_nonzero_and_pauses_writes_at_zero_power(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-6 60s heartbeat updates when P != 0 and suppresses unchanged 0 W writes."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1200", price="2.00", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    notifications = 0

    def _on_update() -> None:
        nonlocal notifications
        notifications += 1

    coordinator.async_add_listener(_on_update)

    # First heartbeat after 61s (> 60s + HA random microsecond jitter)
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    expected_energy = 1.2 * (61.0 / 3600.0)
    expected_cost = expected_energy * 2.0
    assert coordinator.total_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost)
    assert notifications == 1

    # Second heartbeat after another 61s while P != 0
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    expected_energy += 1.2 * (61.0 / 3600.0)
    expected_cost += (1.2 * (61.0 / 3600.0)) * 2.0
    assert coordinator.total_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost)
    assert notifications == 2

    # Transition to 0 W after 30s: final interval integrated, notified ONCE
    freezer.tick(timedelta(seconds=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_energy += 1.2 * (30.0 / 3600.0)
    expected_cost += (1.2 * (30.0 / 3600.0)) * 2.0
    assert coordinator.total_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost)
    assert coordinator.power_kw == 0.0
    assert coordinator.cost_rate_sek_per_hour == 0.0
    assert notifications == 3

    # Subsequent heartbeats at 0 W must NOT trigger redundant notifications
    for _ in range(3):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost)
    assert notifications == 3

    # Price change at 0 W notifies once so total_price_sek_per_kwh updates,
    # whereas an attribute-only update with unchanged price does not notify.
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set(
        "sensor.test_price", "3.00", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()
    assert coordinator.total_price_sek_per_kwh == pytest.approx(3.0)
    assert coordinator.cost_rate_sek_per_hour == 0.0
    assert notifications == 4

    freezer.tick(timedelta(seconds=10))
    hass.states.async_set(
        "sensor.test_price",
        "3.00",
        {"unit_of_measurement": "SEK/kWh", "note": "same_price"},
    )
    await hass.async_block_till_done()
    assert notifications == 4

    # Transition back from 0 W to active load notifies immediately
    freezer.tick(timedelta(seconds=10))
    hass.states.async_set("sensor.test_power", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.power_kw == pytest.approx(0.5)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(1.5)
    assert notifications == 5


@pytest.mark.parametrize(
    ("power_val", "power_unit", "expected_kw"),
    [
        ("2500", "W", 2.5),
        ("2500", "w", 2.5),
        ("2.5", "kW", 2.5),
        ("2.5", "kw", 2.5),
        ("2.5", "KW", 2.5),
        ("1500", None, 1.5),
        ("1500", "", 1.5),
        ("1500", "   ", 1.5),
    ],
)
async def test_unit_normalization_power(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    power_val: str,
    power_unit: str | None,
    expected_kw: float,
) -> None:
    """Verify AC-7 power unit normalization for W, kW, and unitless sensors."""
    _set_sources(
        hass,
        power=power_val,
        power_unit=power_unit,
        price="1.0",
        price_unit="SEK/kWh",
        surcharge=None,
    )
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    assert coordinator.power_kw == pytest.approx(expected_kw)


async def test_unknown_power_unit_logs_warning_and_pauses(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifierar AC-7: okänd effektenhet (t.ex. 'A') loggar varning och pausar integreringen."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1000", power_unit="W", price="2.0", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    freezer.tick(timedelta(minutes=30))
    with caplog.at_level(logging.WARNING):
        hass.states.async_set("sensor.test_power", "10", {"unit_of_measurement": "A"})
        await hass.async_block_till_done()

    assert any(
        rec.levelno == logging.WARNING
        and "A" in rec.message
        and "sensor.test_power" in rec.message
        for rec in caplog.records
    )
    assert coordinator.total_energy_kwh == pytest.approx(0.5)
    assert coordinator.total_cost_sek == pytest.approx(1.0)
    assert coordinator.power_kw is None
    assert coordinator.total_price_sek_per_kwh is None
    assert coordinator.cost_rate_sek_per_hour is None


@pytest.mark.parametrize(
    ("price_val", "price_unit", "surcharge_val", "surcharge_unit", "expected_total"),
    [
        ("145", "öre/kWh", "45", "öre/kWh", 1.90),
        ("145", "ore/kWh", "45", "ore/kWh", 1.90),
        ("145", "ÖRE/kWh", "45", "c/kWh", 1.90),
        ("1.45", "SEK/kWh", "0.45", "kr/kWh", 1.90),
        ("1.45", None, "0.45", "", 1.90),
        ("1.45", "SEK/kWh", None, None, 1.45),
    ],
)
async def test_unit_normalization_price_and_surcharge(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    price_val: str,
    price_unit: str | None,
    surcharge_val: str | None,
    surcharge_unit: str | None,
    expected_total: float,
) -> None:
    """Verify AC-7 price and surcharge normalization for öre/ore/c/SEK/kr/unitless."""
    _set_sources(
        hass,
        power="1000",
        power_unit="W",
        price=price_val,
        price_unit=price_unit,
        surcharge=surcharge_val,
        surcharge_unit=surcharge_unit,
    )
    entry = _create_entry(with_surcharge=surcharge_val is not None)
    coordinator = await _setup_entry(hass, entry)

    assert coordinator.total_price_sek_per_kwh == pytest.approx(expected_total)


async def test_negative_total_price_decreases_accumulated_cost(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-8 negative total price reduces accumulated cost when consuming power."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="2000", price="1.00", surcharge="0.20")
    entry = _create_entry()
    coordinator = await _setup_entry(hass, entry)

    # +1 hour at 2.0 kW, 1.20 SEK/kWh -> 2.0 kWh, 2.40 SEK
    freezer.tick(timedelta(hours=1))
    hass.states.async_set(
        "sensor.test_price", "-0.70", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(2.0)
    assert coordinator.total_cost_sek == pytest.approx(2.40)
    assert coordinator.total_price_sek_per_kwh == pytest.approx(-0.50)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(-1.00)

    # +1 hour at 2.0 kW, -0.50 SEK/kWh -> +2.0 kWh, -1.00 SEK
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(4.0)
    assert coordinator.total_cost_sek == pytest.approx(1.40)


async def test_negative_power_decreases_energy_and_cost_proportionally(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-8 negative power (solar export) decreases both energy and cost."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="2000", price="2.00", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    # +1 hour consuming 2.0 kW at 2.00 SEK/kWh -> 2.0 kWh, 4.00 SEK
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.test_power", "-1500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(2.0)
    assert coordinator.total_cost_sek == pytest.approx(4.0)
    assert coordinator.power_kw == pytest.approx(-1.5)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(-3.0)

    # +1 hour exporting 1.5 kW at 2.00 SEK/kWh -> -1.5 kWh, -3.00 SEK
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(0.5)
    assert coordinator.total_cost_sek == pytest.approx(1.0)


@pytest.mark.parametrize(
    "invalid_state",
    [STATE_UNAVAILABLE, STATE_UNKNOWN, "", "   ", "abc", "NaN", "inf", "-inf"],
)
@pytest.mark.parametrize(
    "broken_entity",
    ["sensor.test_power", "sensor.test_price", "sensor.test_surcharge"],
)
async def test_defensive_handling_of_invalid_or_unavailable_sources(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
    invalid_state: str,
    broken_entity: str,
) -> None:
    """Verify AC-12 finalizes up to outage, pauses without downtime jump, and recovers."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1000", price="1.50", surcharge="0.50")
    entry = _create_entry()
    coordinator = await _setup_entry(hass, entry)

    notifications = 0

    def _on_update() -> None:
        nonlocal notifications
        notifications += 1

    coordinator.async_add_listener(_on_update)

    # Run 30 min valid -> 0.5 kWh, 1.0 SEK, then source becomes invalid.
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set(broken_entity, invalid_state, {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(0.5)
    assert coordinator.total_cost_sek == pytest.approx(1.0)
    assert coordinator.power_kw is None
    assert coordinator.total_price_sek_per_kwh is None
    assert coordinator.cost_rate_sek_per_hour is None
    assert notifications == 1

    # During 2 hours of downtime (including heartbeats), no integration or extra notify occurs.
    for _ in range(2):
        freezer.tick(timedelta(hours=1))
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(0.5)
    assert coordinator.total_cost_sek == pytest.approx(1.0)
    assert notifications == 1

    # Restore valid state: no jump for the 2-hour downtime.
    if broken_entity == "sensor.test_power":
        hass.states.async_set(broken_entity, "2000", {"unit_of_measurement": "W"})
    elif broken_entity == "sensor.test_price":
        hass.states.async_set(broken_entity, "1.50", {"unit_of_measurement": "SEK/kWh"})
    else:
        hass.states.async_set(broken_entity, "0.50", {"unit_of_measurement": "SEK/kWh"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(0.5)
    assert coordinator.total_cost_sek == pytest.approx(1.0)
    assert coordinator.power_kw is not None
    assert coordinator.total_price_sek_per_kwh == pytest.approx(2.0)
    assert notifications == 2

    # Next 30 min integrates cleanly from recovery moment.
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_power = 2.0 if broken_entity == "sensor.test_power" else 1.0
    expected_energy = 0.5 + expected_power * 0.5
    expected_cost = 1.0 + (expected_power * 0.5) * 2.0
    assert coordinator.total_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.total_cost_sek == pytest.approx(expected_cost)


async def test_missing_state_object_and_price_overflow_pause_safely(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify None state objects and infinite total_price overflow pause integration."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1000", price="1.0", surcharge="1.0")
    entry = _create_entry()
    coordinator = await _setup_entry(hass, entry)

    # Overflow total_price = 1e308 + 1e308 -> inf
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set(
        "sensor.test_price", "1e308", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()
    assert coordinator.total_price_sek_per_kwh == pytest.approx(1e308)

    hass.states.async_set(
        "sensor.test_surcharge", "1e308", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()
    assert coordinator.power_kw is None
    assert coordinator.total_price_sek_per_kwh is None

    # Removing an entity (state is None) also stays paused cleanly
    hass.states.async_remove("sensor.test_price")
    hass.states.async_remove("sensor.test_surcharge")
    hass.states.async_remove("sensor.test_power")
    await hass.async_block_till_done()
    assert coordinator.power_kw is None
    assert coordinator.total_price_sek_per_kwh is None


async def test_async_reset_and_restore_helpers(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify async_reset finalizes interval and resets counters, plus restore helpers."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="2000", price="1.50", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    # Restore valid and invalid values
    restored_reset = datetime(2026, 12, 1, 8, 0, 0, tzinfo=UTC)
    coordinator.restore_cost(12.345, restored_reset)
    coordinator.restore_energy(6.789, restored_reset)
    coordinator.restore_cost(float("nan"))
    coordinator.restore_energy(float("inf"))
    assert coordinator.total_cost_sek == 12.345
    assert coordinator.total_energy_kwh == 6.789
    assert coordinator.last_reset == restored_reset

    # Advance 15 min, then reset
    freezer.tick(timedelta(minutes=15))
    await coordinator.async_reset()

    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0
    assert coordinator.last_reset == datetime(2026, 12, 5, 10, 15, 0, tzinfo=UTC)
    assert coordinator.last_update == datetime(2026, 12, 5, 10, 15, 0, tzinfo=UTC)
    assert coordinator.power_kw == pytest.approx(2.0)

    # Advance 30 min after reset -> only post-reset energy/cost accumulated
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(1.0)
    assert coordinator.total_cost_sek == pytest.approx(1.50)


async def test_reset_service_registered_and_targets_entry_without_duplicates(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify power_cost_tracker.reset service resets targeted loaded entries once."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="2000", price="2.00", surcharge=None)
    entry = _create_entry(with_surcharge=False)
    coordinator = await _setup_entry(hass, entry)

    assert hass.services.has_service(DOMAIN, SERVICE_RESET)

    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="Testmätare",
    )
    ent = ent_reg.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_cost",
        config_entry=entry,
        device_id=device.id,
    )

    freezer.tick(timedelta(minutes=30))
    with patch.object(
        coordinator, "async_reset", wraps=coordinator.async_reset
    ) as reset_spy:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_RESET,
            target={"device_id": device.id, "entity_id": ent.entity_id},
            blocking=True,
        )
        assert reset_spy.await_count == 1

    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0
    assert coordinator.last_reset == datetime(2026, 12, 5, 10, 30, 0, tzinfo=UTC)


async def test_unload_cleans_up_listeners_and_timers_without_leaks(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify AC-14 async_unload_entry cleans up state listeners and heartbeat timer."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1000", price="2.00", surcharge="0.50")
    entry = _create_entry()
    coordinator = await _setup_entry(hass, entry)

    notifications = 0

    def _on_update() -> None:
        nonlocal notifications
        notifications += 1

    coordinator.async_add_listener(_on_update)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert coordinator._unsub_callbacks == []
    assert coordinator._started is False

    # Mutate sources and fire heartbeat after unload: must not trigger coordinator
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("sensor.test_power", "5000", {"unit_of_measurement": "W"})
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    assert notifications == 0
    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0


async def test_options_flow_reload_updates_entities_and_clears_surcharge_cleanly(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verify OptionsFlow reload switches source entities, clears surcharge, and leaks nothing."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1000", price="1.00", surcharge="0.50")
    hass.states.async_set("sensor.new_power", "2000", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.new_price", "3.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = _create_entry()
    old_coordinator = await _setup_entry(hass, entry)

    # Trigger OptionsFlow to switch power/price and clear surcharge_entity
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result2 = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.new_power"],
            CONF_PRICE_ENTITY: "sensor.new_price",
            CONF_SURCHARGE_ENTITY: "",
        },
    )
    assert result2["type"] == "create_entry"
    await hass.async_block_till_done()

    # Old coordinator was unloaded cleanly; new coordinator uses updated entities
    assert old_coordinator._started is False
    assert old_coordinator._unsub_callbacks == []

    new_coordinator = entry.runtime_data
    assert new_coordinator is not old_coordinator
    assert new_coordinator.power_entities == ["sensor.new_power"]
    assert new_coordinator.price_entity == "sensor.new_price"
    assert new_coordinator.surcharge_entity is None
    assert new_coordinator.power_kw == pytest.approx(2.0)
    assert new_coordinator.total_price_sek_per_kwh == pytest.approx(3.0)

    # Old entities must no longer affect the new coordinator
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.test_power", "9999", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.test_surcharge", "99.0", {"unit_of_measurement": "SEK/kWh"}
    )
    await hass.async_block_till_done()

    assert new_coordinator.power_kw == pytest.approx(2.0)
    assert new_coordinator.total_price_sek_per_kwh == pytest.approx(3.0)
    assert new_coordinator.total_energy_kwh == 0.0


def test_resolve_source_entities_variants() -> None:
    """Verify resolve_source_entities handles data fallback, options override, cleared lists, and legacy strings."""
    base_data = {
        CONF_NAME: "Test",
        CONF_POWER_ENTITY: "sensor.p1",
        CONF_PRICE_ENTITY: "sensor.pr1",
        CONF_SURCHARGE_ENTITY: "sensor.s1",
    }

    entry_no_opts = MockConfigEntry(domain=DOMAIN, data=base_data, options={})
    assert resolve_source_entities(entry_no_opts) == (
        ["sensor.p1"],
        "sensor.pr1",
        "sensor.s1",
    )

    entry_cleared_implicit = MockConfigEntry(
        domain=DOMAIN,
        data=base_data,
        options={
            CONF_POWER_ENTITY: ["sensor.p2", "sensor.p3", "sensor.p2"],
            CONF_PRICE_ENTITY: "sensor.pr2",
        },
    )
    assert resolve_source_entities(entry_cleared_implicit) == (
        ["sensor.p2", "sensor.p3"],
        "sensor.pr2",
        None,
    )

    entry_cleared_power_list = MockConfigEntry(
        domain=DOMAIN,
        data=base_data,
        options={CONF_POWER_ENTITY: [], CONF_PRICE_ENTITY: "sensor.pr2"},
    )
    assert resolve_source_entities(entry_cleared_power_list) == (
        [],
        "sensor.pr2",
        None,
    )

    entry_with_opt_surcharge = MockConfigEntry(
        domain=DOMAIN,
        data=base_data,
        options={
            CONF_POWER_ENTITY: "sensor.p2",
            CONF_PRICE_ENTITY: "sensor.pr2",
            CONF_SURCHARGE_ENTITY: "sensor.s2",
        },
    )
    assert resolve_source_entities(entry_with_opt_surcharge) == (
        ["sensor.p2"],
        "sensor.pr2",
        "sensor.s2",
    )
    assert normalize_entity_list(None) == []
    assert normalize_entity_list("  sensor.a  ") == ["sensor.a"]


async def test_multiple_mixed_w_and_kw_power_sensors_sum_and_integrate(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-17: blandade W- och kW-sensorer summeras och integreras exakt."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    hass.states.async_set("sensor.p_w1", "500", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p_kw", "1.2", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.p_w2", "300", {"unit_of_measurement": "w"})
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = _create_entry(
        with_surcharge=False,
        power_entities=["sensor.p_w1", "sensor.p_kw", "sensor.p_w2"],
    )
    coordinator = await _setup_entry(hass, entry)

    # 500 W + 1.2 kW (1200 W) + 300 W = 2000 W = 2.0 kW
    assert coordinator.power_kw == pytest.approx(2.0)
    assert coordinator.cost_rate_sek_per_hour == pytest.approx(4.0)

    # Integrera 30 min -> 1.0 kWh, 2.0 SEK, uppdatera därefter kW-sensorn till 2.2 kW -> 3.0 kW totalt
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.p_kw", "2.2", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(1.0)
    assert coordinator.total_cost_sek == pytest.approx(2.0)
    assert coordinator.power_kw == pytest.approx(3.0)

    # Nästa 30 min -> +1.5 kWh = 2.5 kWh, +3.0 SEK = 5.0 SEK
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.p_w1", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(2.5)
    assert coordinator.total_cost_sek == pytest.approx(5.0)
    assert coordinator.power_kw == pytest.approx(2.5)


async def test_empty_power_entities_list_tracks_zero_watt_without_pause(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-17: tom lista [] rapporterar 0.0 kW utan att pausa eller krascha."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    _set_sources(hass, power="1500", price="1.50", surcharge=None)
    entry = _create_entry(with_surcharge=False, power_entities=[])
    coordinator = await _setup_entry(hass, entry)

    assert coordinator.power_entities == []
    assert coordinator.power_kw == 0.0
    assert coordinator.total_price_sek_per_kwh == pytest.approx(1.5)
    assert coordinator.cost_rate_sek_per_hour == 0.0
    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0

    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert coordinator.power_kw == 0.0
    assert coordinator.total_energy_kwh == 0.0


async def test_partial_and_total_invalid_power_sensors_in_list(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-17: enskilda ogiltiga effektsensorer skippas; totalt bortfall pausar."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    hass.states.async_set("sensor.p_a", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p_b", "0.5", {"unit_of_measurement": "kW"})
    hass.states.async_set("sensor.p_c", STATE_UNAVAILABLE, {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = _create_entry(
        with_surcharge=False,
        power_entities=["sensor.p_a", "sensor.p_b", "sensor.p_c"],
    )
    coordinator = await _setup_entry(hass, entry)

    # Endast giltiga sensorer summeras: 1000 W + 0.5 kW = 1.5 kW
    assert coordinator.power_kw == pytest.approx(1.5)

    # Gör sensor.p_b icke-numerisk och ta bort sensor.p_c: sensor.p_a håller mätningen igång
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.p_b", "not_a_number", {"unit_of_measurement": "kW"})
    hass.states.async_remove("sensor.p_c")
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(0.75)
    assert coordinator.total_cost_sek == pytest.approx(1.5)
    assert coordinator.power_kw == pytest.approx(1.0)
    assert coordinator.total_price_sek_per_kwh == pytest.approx(2.0)

    # När även den sista effektsensorn blir unknown ska integreringen pausas
    freezer.tick(timedelta(minutes=30))
    hass.states.async_set("sensor.p_a", STATE_UNKNOWN, {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.total_energy_kwh == pytest.approx(1.25)
    assert coordinator.total_cost_sek == pytest.approx(2.5)
    assert coordinator.power_kw is None
    assert coordinator.total_price_sek_per_kwh is None
    assert coordinator.cost_rate_sek_per_hour is None

    # Återhämtning från totalt effektbortfall sker utan retroaktivt hopp
    freezer.tick(timedelta(hours=2))
    hass.states.async_set("sensor.p_b", "2.0", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()

    assert coordinator.power_kw == pytest.approx(2.0)
    assert coordinator.total_energy_kwh == pytest.approx(1.25)


async def test_options_flow_add_remove_clear_power_sensors_reloads_and_preserves_totals(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-17: tillägg, borttagning och rensning av effektsensorer över omladdning."""
    freezer.move_to("2026-12-05T10:00:00+00:00")
    hass.states.async_set("sensor.p1", "1000", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.p2", "2.0", {"unit_of_measurement": "kW"})
    hass.states.async_set(
        "sensor.test_price", "2.00", {"unit_of_measurement": "SEK/kWh"}
    )

    entry = _create_entry(with_surcharge=False, power_entities=["sensor.p1"])
    await _setup_entry(hass, entry)

    # Integrera 30 min på sensor.p1 (1 kW) -> 0.5 kWh, 1.0 SEK
    freezer.tick(timedelta(minutes=30))
    init1 = await hass.config_entries.options.async_init(entry.entry_id)
    save1 = await hass.config_entries.options.async_configure(
        init1["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.p1", "sensor.p2"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert save1["type"] == "create_entry"
    await hass.async_block_till_done()

    coord1 = entry.runtime_data
    assert coord1.power_entities == ["sensor.p1", "sensor.p2"]
    assert coord1.power_kw == pytest.approx(3.0)
    assert coord1.total_energy_kwh == pytest.approx(0.5)
    assert coord1.total_cost_sek == pytest.approx(1.0)

    # Integrera 20 min med båda sensorerna (3 kW * 1/3 h = +1.0 kWh -> 1.5 kWh)
    freezer.tick(timedelta(minutes=20))
    init2 = await hass.config_entries.options.async_init(entry.entry_id)
    save2 = await hass.config_entries.options.async_configure(
        init2["flow_id"],
        user_input={
            CONF_POWER_ENTITY: ["sensor.p2"],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert save2["type"] == "create_entry"
    await hass.async_block_till_done()

    coord2 = entry.runtime_data
    assert coord2.power_entities == ["sensor.p2"]
    assert coord2.power_kw == pytest.approx(2.0)
    assert coord2.total_energy_kwh == pytest.approx(1.5)

    # Ändringar på borttagna sensor.p1 ska inte längre påverka beräkningen
    hass.states.async_set("sensor.p1", "9000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coord2.power_kw == pytest.approx(2.0)

    # Rensa listan helt i OptionsFlow -> 0.0 kW och sensor.p2 ignoreras
    init3 = await hass.config_entries.options.async_init(entry.entry_id)
    save3 = await hass.config_entries.options.async_configure(
        init3["flow_id"],
        user_input={
            CONF_POWER_ENTITY: [],
            CONF_PRICE_ENTITY: "sensor.test_price",
        },
    )
    assert save3["type"] == "create_entry"
    await hass.async_block_till_done()

    coord3 = entry.runtime_data
    assert coord3.power_entities == []
    assert coord3.power_kw == 0.0
    assert coord3.total_energy_kwh == pytest.approx(1.5)
    hass.states.async_set("sensor.p2", "5.0", {"unit_of_measurement": "kW"})
    await hass.async_block_till_done()
    assert coord3.power_kw == 0.0


async def test_session_tracker_lifecycle_delay_cancel_events_and_reset_isolation(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar AC-5, AC-6 och AC-7: körningsstart, paus < väntetid, avslut, events och reset-isolering."""
    freezer.move_to("2026-12-06T12:00:00+00:00")
    _set_sources(hass, power="0", price="2.00", surcharge=None)

    started_events: list[dict[str, Any]] = []
    finished_events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        EVENT_SESSION_STARTED, lambda ev: started_events.append(dict(ev.data))
    )
    hass.bus.async_listen(
        EVENT_SESSION_FINISHED, lambda ev: finished_events.append(dict(ev.data))
    )

    entry = _create_entry(
        with_surcharge=False,
        options={
            CONF_ENABLE_SESSION_TRACKER: True,
            CONF_SESSION_START_THRESHOLD_W: 20.0,
            CONF_SESSION_STOP_THRESHOLD_W: 5.0,
            CONF_SESSION_FINISH_DELAY_MIN: 3.0,
        },
    )
    coordinator = await _setup_entry(hass, entry)
    assert coordinator.session_active is False
    assert len(started_events) == 0

    # 15 W ligger över stopptröskeln (5 W) men under/på starttröskeln (20 W) -> startar INTE
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("sensor.test_power", "15", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.session_active is False
    assert len(started_events) == 0

    # 2000 W > 20 W startar körningen direkt! (t = 12:06:00)
    freezer.tick(timedelta(minutes=1))
    hass.states.async_set("sensor.test_power", "2000", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.session_active is True
    assert coordinator.session_waiting_for_finish is False
    assert len(started_events) == 1
    assert started_events[0]["entry_id"] == entry.entry_id
    assert started_events[0]["device_id"] is not None
    assert started_events[0]["name"] == "Testmätare"
    assert started_events[0]["power_w"] == pytest.approx(2000.0)
    assert started_events[0]["start_threshold_w"] == pytest.approx(20.0)
    assert started_events[0]["stop_threshold_w"] == pytest.approx(5.0)

    # Kör 25 min på 2000 W och gå ner i hysteresbandet (10 W: <= 20 W men > 5 W)
    # Eftersom 10 W > stopptröskeln (5 W) ska INGEN nedräkning starta!
    freezer.tick(timedelta(minutes=25))
    hass.states.async_set("sensor.test_power", "10", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.session_active is True
    assert coordinator.session_waiting_for_finish is False

    # Kör 5 min på 10 W och sjunk sedan till 4 W (<= 5 W stopptröskel) -> nu startar väntetimern!
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("sensor.test_power", "4", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    expected_e_30m = (2.0 * (25.0 / 60.0)) + (0.010 * (5.0 / 60.0))
    assert coordinator.session_active is True
    assert coordinator.session_waiting_for_finish is True
    assert coordinator.session_duration_seconds == pytest.approx(1800.0)
    assert coordinator.session_energy_kwh == pytest.approx(expected_e_30m)

    # Paus i bara 2 min (< 3 min väntetid) och sedan upp till 8 W (> 5 W stopptröskel, men < 20 W start)
    # -> avbryter nedräkningen och fortsätter körningen!
    freezer.tick(timedelta(minutes=2))
    hass.states.async_set("sensor.test_power", "8", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()

    assert coordinator.session_active is True
    assert coordinator.session_waiting_for_finish is False
    assert len(finished_events) == 0

    # Kör 15 min på 8 W och gå sedan ner till 0 W (<= 5 W)
    freezer.tick(timedelta(minutes=15))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.session_waiting_for_finish is True

    # Under väntetiden vid 0 W uppdateras fortfarande körningstiden vid heartbeat
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert coordinator.session_active is True

    # Låt resterande väntetid (totalt 3 min = 180 s från övergången till 0 W) löpa ut
    freezer.tick(timedelta(seconds=119))
    async_fire_time_changed_exact(hass, dt_util.utcnow())
    await hass.async_block_till_done()

    assert coordinator.session_active is False
    assert coordinator.session_waiting_for_finish is False
    assert len(finished_events) == 1

    expected_duration = (25 + 5 + 2 + 15 + 3) * 60.0  # 3000 s = 50.0 min
    expected_energy = expected_e_30m + (0.004 * (2.0 / 60.0)) + (0.008 * (15.0 / 60.0))
    expected_cost_excl = expected_energy * 2.0
    expected_cost_incl = expected_cost_excl * 1.25

    assert coordinator.session_duration_seconds == pytest.approx(expected_duration)
    assert coordinator.session_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.session_cost_incl_vat_sek == pytest.approx(expected_cost_incl)
    assert finished_events[0]["duration_seconds"] == pytest.approx(expected_duration)
    assert finished_events[0]["duration_minutes"] == pytest.approx(50.0)
    assert finished_events[0]["energy_kwh"] == pytest.approx(expected_energy)
    assert finished_events[0]["cost_sek"] == pytest.approx(expected_cost_excl)
    assert finished_events[0]["cost_incl_vat_sek"] == pytest.approx(expected_cost_incl)

    # AC-7: Nollställning av totalräknarna lämnar senaste körningen helt orörd!
    await coordinator.async_reset()
    assert coordinator.total_energy_kwh == 0.0
    assert coordinator.total_cost_sek == 0.0
    assert coordinator.session_duration_seconds == pytest.approx(expected_duration)
    assert coordinator.session_energy_kwh == pytest.approx(expected_energy)
    assert coordinator.session_cost_incl_vat_sek == pytest.approx(expected_cost_incl)

    # Nästa körning nollställer körningsräknarna automatiskt
    freezer.tick(timedelta(minutes=10))
    hass.states.async_set("sensor.test_power", "500", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.session_active is True
    assert coordinator.session_duration_seconds == 0.0
    assert coordinator.session_energy_kwh == 0.0
    assert coordinator.session_cost_sek == 0.0
    assert len(started_events) == 2


async def test_session_tracker_zero_delay_unavailable_power_and_initial_active(
    hass: HomeAssistant,
    enable_custom_integrations_for_test: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Verifierar direktavslut vid 0 min väntetid, bortfall av effektsensor samt start vid redan aktiv effekt."""
    freezer.move_to("2026-12-06T14:00:00+00:00")
    _set_sources(hass, power="800", price="1.00", surcharge=None)

    started_events: list[dict[str, Any]] = []
    finished_events: list[dict[str, Any]] = []
    hass.bus.async_listen(
        EVENT_SESSION_STARTED, lambda ev: started_events.append(dict(ev.data))
    )
    hass.bus.async_listen(
        EVENT_SESSION_FINISHED, lambda ev: finished_events.append(dict(ev.data))
    )

    entry = _create_entry(
        with_surcharge=False,
        options={
            CONF_ENABLE_SESSION_TRACKER: True,
            CONF_SESSION_START_THRESHOLD_W: 10.0,
            CONF_SESSION_STOP_THRESHOLD_W: 5.0,
            CONF_SESSION_FINISH_DELAY_MIN: 0.0,
        },
    )
    coordinator = await _setup_entry(hass, entry)

    # Effekten var redan 800 W vid start -> körningen startade med giltigt device_id
    assert coordinator.session_active is True
    assert len(started_events) == 1
    assert started_events[0]["device_id"] is not None

    # Tillfälligt bortfall av effektsensor avslutar inte pågående körning
    freezer.tick(timedelta(minutes=15))
    hass.states.async_set(
        "sensor.test_power", STATE_UNAVAILABLE, {"unit_of_measurement": "W"}
    )
    await hass.async_block_till_done()
    assert coordinator.session_active is True
    assert len(finished_events) == 0

    # När effekten återkommer på <= 10 W med 0 min väntetid avslutas körningen direkt
    freezer.tick(timedelta(minutes=5))
    hass.states.async_set("sensor.test_power", "0", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert coordinator.session_active is False
    assert len(finished_events) == 1
    assert coordinator.session_duration_seconds == pytest.approx(1200.0)
    assert coordinator.session_energy_kwh == pytest.approx(0.8 * 0.25)

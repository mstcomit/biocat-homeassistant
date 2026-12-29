"""Integration lifecycle and service tests."""

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watercryst.api import (
    WaterCrystAPIError,
    WaterCrystAuthenticationError,
    WaterCrystUnsupportedOperationError,
)


async def test_service_targets_correct_entry_and_survives_unload(hass, clients):
    """A service call affects only the entry that owns the selected entity."""
    first = MockConfigEntry(
        domain="watercryst", data={"api_key": "first", "device_name": "Kitchen"}
    )
    second = MockConfigEntry(
        domain="watercryst", data={"api_key": "second", "device_name": "Cellar"}
    )
    first.add_to_hass(hass)
    assert await hass.config_entries.async_setup(first.entry_id)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    registry = er.async_get(hass)
    entity_id = next(
        entry.entity_id
        for entry in er.async_entries_for_config_entry(registry, second.entry_id)
        if entry.domain == "sensor"
    )
    await hass.services.async_call(
        "watercryst",
        "pause_leakage_protection",
        {"entity_id": entity_id, "minutes": 10},
        blocking=True,
    )
    clients["second"].pause_leakage_protection.assert_awaited_once_with(10)
    clients["first"].pause_leakage_protection.assert_not_awaited()
    assert await hass.config_entries.async_unload(first.entry_id)
    assert hass.services.has_service("watercryst", "pause_leakage_protection")
    assert second.state is ConfigEntryState.LOADED


async def test_service_failure_is_reported(hass, clients):
    """API failures must not appear as successful service calls."""
    entry = MockConfigEntry(
        domain="watercryst", data={"api_key": "key", "device_name": "Kitchen"}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    clients["key"].pause_leakage_protection.side_effect = WaterCrystAPIError("failure")
    registry = er.async_get(hass)
    entity_id = next(iter(er.async_entries_for_config_entry(registry, entry.entry_id))).entity_id
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "watercryst",
            "pause_leakage_protection",
            {"entity_id": entity_id, "minutes": 10},
            blocking=True,
        )


async def test_diagnostics_do_not_export_identifiers_or_raw_data(hass, clients):
    """Diagnostics avoid credentials and raw potentially sensitive API data."""
    from custom_components.watercryst.diagnostics import async_get_config_entry_diagnostics

    entry = MockConfigEntry(
        domain="watercryst",
        unique_id="secret-prefix...secret-suffix",
        data={"api_key": "secret-api-key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert "secret" not in repr(result)
    assert "waterProtection" not in repr(result)


async def test_migration_preserves_entity_and_device(hass, clients):
    """Existing entity IDs, device IDs and customizations survive migration."""
    entry = MockConfigEntry(
        domain="watercryst", version=1, unique_id="old-key-fragments",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("watercryst", "Kitchen")},
        name="Kitchen",
    )
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", "watercryst", "Kitchen_mode",
        config_entry=entry, device_id=device.id, suggested_object_id="my_custom_mode",
    )
    registry.async_update_entity(old.entity_id, name="Custom mode")
    assert await hass.config_entries.async_setup(entry.entry_id)
    migrated = registry.async_get(old.entity_id)
    assert migrated.unique_id == f"{entry.entry_id}_mode"
    assert migrated.name == "Custom mode"
    assert migrated.device_id == device.id
    assert devices.async_get(device.id).identifiers == {("watercryst", entry.entry_id)}
    assert entry.unique_id == entry.entry_id
    assert entry.version == 2


async def test_auth_failure_in_optional_consumption_starts_reauth(hass):
    """Authentication errors must not be hidden by optional statistics."""
    from unittest.mock import AsyncMock, patch

    client = AsyncMock()
    client.get_state.return_value = {"online": True, "mode": {"id": "WT"}}
    client.get_daily_consumption.side_effect = WaterCrystAuthenticationError("bad key")
    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="device",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.watercryst.WaterCrystClient", return_value=client):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert any(
        flow["context"]["source"] == "reauth"
        for flow in hass.config_entries.flow.async_progress_by_handler("watercryst")
    )


async def test_optional_endpoints_do_not_block_other_entities(hass):
    """Unsupported measurements and statistics leave other entities working."""
    from unittest.mock import AsyncMock, patch

    client = AsyncMock()
    client.get_state.return_value = {"online": True, "mode": {"id": "WT"}}
    client.get_daily_consumption.side_effect = WaterCrystUnsupportedOperationError()
    client.get_total_consumption.return_value = 50
    client.get_measurements_direct.side_effect = WaterCrystUnsupportedOperationError()
    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="device",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.watercryst.WaterCrystClient", return_value=client):
        assert await hass.config_entries.async_setup(entry.entry_id)
    data = entry.runtime_data["state_coordinator"].data
    assert data["daily_consumption"] is None
    assert data["total_consumption"] == 50
    assert not entry.runtime_data["measurements_coordinator"].last_update_success


async def test_same_device_name_creates_separate_devices(hass, clients):
    """Entries sharing a friendly name must not share entities or devices."""
    entries = [
        MockConfigEntry(
            domain="watercryst", version=2, unique_id=f"device-{index}",
            data={"api_key": f"key-{index}", "device_name": "BIOCAT"},
        )
        for index in range(2)
    ]
    for entry in entries:
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    devices = dr.async_get(hass)
    first = dr.async_entries_for_config_entry(devices, entries[0].entry_id)
    second = dr.async_entries_for_config_entry(devices, entries[1].entry_id)
    assert len(first) == len(second) == 1
    assert first[0].id != second[0].id
    registry = er.async_get(hass)
    assert er.async_get(hass).async_get_entity_id(
        "sensor", "watercryst", f"{entries[0].entry_id}_mode"
    )
    assert registry.async_get_entity_id(
        "sensor", "watercryst", f"{entries[1].entry_id}_mode"
    )


@pytest.mark.parametrize("data", [{"online": True}, {"online": True, "waterProtection": {}}])
async def test_missing_protection_data_does_not_report_safe_state(hass, clients, data):
    """Missing protection data is unknown, rather than an assumed safe state."""
    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="device",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data["state_coordinator"]
    coordinator.async_set_updated_data(data)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    for domain, key in (
        ("switch", "water_supply"),
        ("switch", "leakage_protection"),
        ("binary_sensor", "water_supply"),
        ("binary_sensor", "leakage_protection"),
    ):
        entity_id = registry.async_get_entity_id(domain, "watercryst", f"{entry.entry_id}_{key}")
        assert hass.states.get(entity_id).state == "unknown"


async def test_leakage_protection_switch_updates_when_paused(hass, clients):
    """A paused switch reports its state and pause attributes."""
    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="device",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data["state_coordinator"]
    entity_id = er.async_get(hass).async_get_entity_id(
        "switch", "watercryst", f"{entry.entry_id}_leakage_protection"
    )
    coordinator.async_set_updated_data(
        {"online": True, "waterProtection": {"absenceModeEnabled": False}}
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"

    pause_until = "2999-01-01T00:00:00Z"
    coordinator.async_set_updated_data(
        {"online": True, "waterProtection": {"pauseLeakageProtectionUntilUTC": pause_until}}
    )
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.state == "off"
    assert state.attributes["paused_until"] == pause_until
    assert state.attributes["is_paused"] is True


async def test_home_assistant_serves_local_brand_with_logo_fallback(hass, clients):
    """The Home Assistant brands resolver finds the installed icon and logo fallback."""
    from pathlib import Path

    from homeassistant.components.brands import BrandsIntegrationView

    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="device",
        data={"api_key": "key", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    view = BrandsIntegrationView(hass)
    icon = await view._serve_from_custom_integration("watercryst", "icon.png")
    logo = await view._serve_from_custom_integration("watercryst", "logo.png")
    expected = (Path(__file__).parent.parent / "custom_components/watercryst/brand/icon.png").read_bytes()
    assert icon is not None and icon.body == expected
    assert logo is not None and logo.body == expected

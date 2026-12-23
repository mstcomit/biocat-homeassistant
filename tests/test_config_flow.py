"""Tests for configuring and reauthenticating a WaterCryst entry."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant.common import MockConfigEntry

from custom_components.watercryst.api import (
    WaterCrystAPIError,
    WaterCrystAuthenticationError,
)
from custom_components.watercryst.config_flow import validate_input


async def test_validation_rejects_empty_state(hass):
    """An empty API response must not be accepted as working credentials."""
    client = AsyncMock()
    client.get_state.return_value = {}
    with patch("custom_components.watercryst.config_flow.WaterCrystClient", return_value=client):
        with pytest.raises(WaterCrystAPIError):
            await validate_input(hass, "key")
    client.close.assert_awaited_once()


async def test_config_flow_checks_credentials_and_duplicates(hass, clients):
    """Only valid, non-duplicate API keys create entries."""
    with patch(
        "custom_components.watercryst.config_flow.validate_input", new_callable=AsyncMock
    ) as validate:
        result = await hass.config_entries.flow.async_init(
            "watercryst", context={"source": config_entries.SOURCE_USER}
        )
        validate.side_effect = WaterCrystAuthenticationError("bad key")
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "bad", "device_name": "Kitchen"}
        )
        assert result["errors"]["base"] == "invalid_auth"
        validate.side_effect = WaterCrystAPIError("offline")
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "bad", "device_name": "Kitchen"}
        )
        assert result["errors"]["base"] == "cannot_connect"
        validate.side_effect = None
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "secret", "device_name": "Kitchen"}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert "secret" not in result["result"].unique_id
        duplicate = await hass.config_entries.flow.async_init(
            "watercryst", context={"source": config_entries.SOURCE_USER}
        )
        duplicate = await hass.config_entries.flow.async_configure(
            duplicate["flow_id"], {"api_key": "secret", "device_name": "Other"}
        )
        assert duplicate["reason"] == "already_configured"


async def test_reauthentication_updates_existing_entry(hass, clients):
    """A new key updates the original entry rather than creating a device."""
    entry = MockConfigEntry(
        domain="watercryst", version=2, unique_id="stable",
        data={"api_key": "old", "device_name": "Kitchen"},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    with patch(
        "custom_components.watercryst.config_flow.validate_input", new_callable=AsyncMock
    ):
        result = await hass.config_entries.flow.async_init(
            "watercryst",
            context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
            data=entry.data,
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"api_key": "new"}
        )
        assert result["reason"] == "reauth_successful"
        assert entry.data["api_key"] == "new"
        assert entry.unique_id == "stable"

"""Diagnostics support for WaterCryst BIOCAT integration."""
from __future__ import annotations

from typing import Any, Dict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, config_entry: ConfigEntry
) -> Dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = config_entry.runtime_data
    state_coordinator = data["state_coordinator"]
    measurements_coordinator = data["measurements_coordinator"]

    diagnostics = {
        "config_entry": {
            "title": config_entry.title,
            "version": config_entry.version,
            "domain": config_entry.domain,
        },
        "coordinators": {
            "state": {
                "last_update_success": state_coordinator.last_update_success,
                "update_interval": str(state_coordinator.update_interval),
            },
            "measurements": {
                "last_update_success": measurements_coordinator.last_update_success,
                "update_interval": str(measurements_coordinator.update_interval),
            },
        },
    }

    return diagnostics
"""Services for WaterCryst BIOCAT integration."""
from __future__ import annotations

import logging
from typing import Any, Dict

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .api import WaterCrystAPIError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Service schemas
PAUSE_LEAKAGE_PROTECTION_SCHEMA = vol.Schema(
    {
        vol.Required("entity_id"): cv.entity_ids,
        vol.Required("minutes"): vol.All(vol.Coerce(int), vol.Range(min=1, max=4320)),
    }
)

SERVICE_PAUSE_LEAKAGE_PROTECTION = "pause_leakage_protection"


async def async_setup_services(hass: HomeAssistant) -> None:
    """Set up services for WaterCryst integration."""

    async def pause_leakage_protection(call: ServiceCall) -> None:
        """Handle pause leakage protection service call."""
        entity_ids = call.data["entity_id"]
        minutes = call.data["minutes"]

        registry = er.async_get(hass)
        entries = {}
        for entity_id in entity_ids:
            entity = registry.async_get(entity_id)
            entry = (
                hass.config_entries.async_get_entry(entity.config_entry_id)
                if entity and entity.config_entry_id
                else None
            )
            if (
                entity is None
                or entity.platform != DOMAIN
                or entry is None
                or entry.state is not ConfigEntryState.LOADED
            ):
                raise ServiceValidationError(
                    f"Entity {entity_id} is not associated with a loaded WaterCryst device"
                )
            entries[entry.entry_id] = entry.runtime_data

        for entry_data in entries.values():
            try:
                await entry_data["client"].pause_leakage_protection(minutes)
                await entry_data["state_coordinator"].async_request_refresh()
            except WaterCrystAPIError as err:
                raise HomeAssistantError("Failed to pause leakage protection") from err

    # Register the service
    hass.services.async_register(
        DOMAIN,
        SERVICE_PAUSE_LEAKAGE_PROTECTION,
        pause_leakage_protection,
        schema=PAUSE_LEAKAGE_PROTECTION_SCHEMA,
    )
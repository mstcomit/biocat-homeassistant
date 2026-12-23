"""Config flow for WaterCryst BIOCAT."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import WaterCrystAPIError, WaterCrystAuthenticationError, WaterCrystClient
from .const import CONF_API_KEY, CONF_DEVICE_NAME, DOMAIN

_LOGGER = logging.getLogger(__name__)

API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): API_KEY_SELECTOR,
        vol.Required(CONF_DEVICE_NAME, default="BIOCAT"): str,
    }
)
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_API_KEY): API_KEY_SELECTOR})


async def validate_input(hass: HomeAssistant, api_key: str) -> None:
    """Validate credentials and verify the state response."""
    client = WaterCrystClient(api_key, async_get_clientsession(hass))
    try:
        state = await client.get_state()
        if not isinstance(state, dict) or not any(
            key in state for key in ("online", "mode", "waterProtection")
        ):
            raise WaterCrystAPIError("The API returned an invalid state")
    finally:
        await client.close()


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for WaterCryst BIOCAT."""

    VERSION = 2

    def _key_already_configured(self, api_key: str, exclude_entry_id: str | None = None) -> bool:
        """Check duplicate credentials without exposing them in an identifier."""
        return any(
            entry.entry_id != exclude_entry_id and entry.data.get(CONF_API_KEY) == api_key
            for entry in self._async_current_entries()
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Configure a device."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if self._key_already_configured(user_input[CONF_API_KEY]):
                return self.async_abort(reason="already_configured")
            try:
                await validate_input(self.hass, user_input[CONF_API_KEY])
            except WaterCrystAuthenticationError:
                errors["base"] = "invalid_auth"
            except WaterCrystAPIError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error validating WaterCryst credentials")
                errors["base"] = "unknown"
            else:
                await self.async_set_unique_id(uuid4().hex)
                return self.async_create_entry(
                    title=user_input[CONF_DEVICE_NAME], data=user_input
                )
        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> FlowResult:
        """Start reauthentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Replace an expired API key without replacing the entry."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            if self._key_already_configured(user_input[CONF_API_KEY], entry.entry_id):
                return self.async_abort(reason="already_configured")
            try:
                await validate_input(self.hass, user_input[CONF_API_KEY])
            except WaterCrystAuthenticationError:
                errors["base"] = "invalid_auth"
            except WaterCrystAPIError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Unexpected error validating WaterCryst credentials")
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors
        )

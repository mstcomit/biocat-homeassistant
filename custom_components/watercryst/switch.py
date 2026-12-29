"""Switch platform for WaterCryst BIOCAT integration."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import WaterCrystClient, WaterCrystAPIError
from .const import (
    CONF_DEVICE_NAME,
    DOMAIN,
    ICON_ABSENCE_MODE,
    ICON_WATER_SUPPLY,
    MANUFACTURER,
    MODEL,
)

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up WaterCryst switches based on a config entry."""
    data = config_entry.runtime_data
    state_coordinator = data["state_coordinator"]
    client = data["client"]
    device_name = config_entry.data[CONF_DEVICE_NAME]

    entities = [
        WaterCrystAbsenceModeSwitch(state_coordinator, client, device_name),
        WaterCrystWaterSupplySwitch(state_coordinator, client, device_name),
        WaterCrystLeakageProtectionSwitch(state_coordinator, client, device_name),
    ]

    async_add_entities(entities)


class WaterCrystSwitchEntity(CoordinatorEntity, SwitchEntity):
    """Base WaterCryst switch entity."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, client: WaterCrystClient, device_name: str, switch_type: str):
        """Initialize the switch."""
        super().__init__(coordinator)
        self._client = client
        self._device_name = device_name
        self._switch_type = switch_type
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{switch_type}"
        self._attr_translation_key = switch_type

    @property
    def device_info(self) -> DeviceInfo:
        """Return the device info."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.config_entry.entry_id)},
            name=self._device_name,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )


class WaterCrystAbsenceModeSwitch(WaterCrystSwitchEntity):
    """Switch for controlling absence mode."""

    def __init__(self, coordinator, client: WaterCrystClient, device_name: str):
        """Initialize the absence mode switch."""
        super().__init__(coordinator, client, device_name, "absence_mode")
        self._attr_icon = ICON_ABSENCE_MODE

    @property
    def is_on(self) -> Optional[bool]:
        """Return true if absence mode is enabled."""
        water_protection = self.coordinator.data.get("waterProtection")
        return water_protection.get("absenceModeEnabled") if water_protection else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on absence mode."""
        try:
            await self._client.enable_absence_mode()
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to enable absence mode") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off absence mode."""
        try:
            await self._client.disable_absence_mode()
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to disable absence mode") from err


class WaterCrystWaterSupplySwitch(WaterCrystSwitchEntity):
    """Switch for controlling water supply."""

    def __init__(self, coordinator, client: WaterCrystClient, device_name: str):
        """Initialize the water supply switch."""
        super().__init__(coordinator, client, device_name, "water_supply")
        self._attr_icon = ICON_WATER_SUPPLY

    @property
    def is_on(self) -> Optional[bool]:
        """Return true if water supply is open."""
        mode = self.coordinator.data.get("mode") or {}
        mode_id = mode.get("id")
        return mode_id != "WO" if mode_id else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Open water supply."""
        try:
            await self._client.open_water_supply()
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to open water supply") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Close water supply."""
        try:
            await self._client.close_water_supply()
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to close water supply") from err


class WaterCrystLeakageProtectionSwitch(WaterCrystSwitchEntity):
    """Switch for controlling leakage protection (pause/unpause)."""

    def __init__(self, coordinator, client: WaterCrystClient, device_name: str):
        """Initialize the leakage protection switch."""
        super().__init__(coordinator, client, device_name, "leakage_protection")
        self._attr_icon = "mdi:shield-check"

    @property
    def is_on(self) -> Optional[bool]:
        """Return true if leakage protection is active."""
        return WaterCrystClient.leakage_protection_active(
            self.coordinator.data.get("waterProtection")
        )

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate leakage protection (unpause)."""
        try:
            await self._client.unpause_leakage_protection()
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to unpause leakage protection") from err

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Pause leakage protection for 60 minutes."""
        try:
            # Default pause for 60 minutes when turned off
            await self._client.pause_leakage_protection(60)
            # Request an immediate update
            await self.coordinator.async_request_refresh()
        except WaterCrystAPIError as err:
            raise HomeAssistantError("Failed to pause leakage protection") from err

    @property
    def extra_state_attributes(self):
        """Return additional state attributes."""
        water_protection = self.coordinator.data.get("waterProtection", {})
        pause_until = water_protection.get("pauseLeakageProtectionUntilUTC")
        
        attributes = {}
        if pause_until:
            attributes["paused_until"] = pause_until
            pause_datetime = WaterCrystClient.parse_datetime(pause_until)
            if pause_datetime:
                is_paused = datetime.now(pause_datetime.tzinfo) < pause_datetime
                attributes["is_paused"] = is_paused
        
        return attributes
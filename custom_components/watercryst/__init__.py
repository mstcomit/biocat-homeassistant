"""The WaterCryst BIOCAT integration."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any, Dict, TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    WaterCrystAPIError,
    WaterCrystAuthenticationError,
    WaterCrystClient,
    WaterCrystConnectionError,
    WaterCrystUnsupportedOperationError,
)
from .const import (
    CONF_API_KEY,
    CONF_DEVICE_NAME,
    DOMAIN,
    PLATFORMS,
    UPDATE_INTERVAL,
    MEASUREMENTS_UPDATE_INTERVAL,
)
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


class WaterCrystData(TypedDict):
    """Objects belonging to one config entry."""

    client: WaterCrystClient
    state_coordinator: WaterCrystStateCoordinator
    measurements_coordinator: WaterCrystMeasurementsCoordinator


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Preserve existing entity and device registry entries when changing IDs."""
    if entry.version != 1:
        return entry.version == 2

    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    prefix = f"{entry.data[CONF_DEVICE_NAME]}_"
    migrations = []
    for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if entity.unique_id.startswith(f"{entry.entry_id}_"):
            continue
        if not entity.unique_id.startswith(prefix):
            raise ConfigEntryError(f"Cannot migrate entity {entity.entity_id}: unexpected unique ID")
        new_id = f"{entry.entry_id}_{entity.unique_id[len(prefix):]}"
        existing = entity_registry.async_get_entity_id(entity.domain, DOMAIN, new_id)
        if existing and existing != entity.entity_id:
            raise ConfigEntryError(f"Cannot migrate entity {entity.entity_id}: unique ID already exists")
        migrations.append((entity.entity_id, new_id))

    devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    for device in devices:
        old_id = (DOMAIN, entry.data[CONF_DEVICE_NAME])
        if old_id in device.identifiers:
            existing = device_registry.async_get_device(identifiers={(DOMAIN, entry.entry_id)})
            if existing and existing.id != device.id:
                raise ConfigEntryError("Cannot migrate WaterCryst device: identifier already exists")

    for entity_id, new_id in migrations:
        entity_registry.async_update_entity(entity_id, new_unique_id=new_id)
    for device in devices:
        old_id = (DOMAIN, entry.data[CONF_DEVICE_NAME])
        if old_id in device.identifiers:
            device_registry.async_update_device(
                device.id,
                new_identifiers=(device.identifiers - {old_id}) | {(DOMAIN, entry.entry_id)},
            )
    hass.config_entries.async_update_entry(entry, version=2, unique_id=entry.entry_id)
    return True


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register integration-wide services."""
    await async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[WaterCrystData]) -> bool:
    """Set up WaterCryst BIOCAT from a config entry."""
    _LOGGER.debug("Setting up WaterCryst BIOCAT integration")
    session = async_get_clientsession(hass)
    client = WaterCrystClient(entry.data[CONF_API_KEY], session)

    # Create coordinators for different data types
    _LOGGER.debug("Creating coordinators")
    state_coordinator = WaterCrystStateCoordinator(hass, entry, client)
    measurements_coordinator = WaterCrystMeasurementsCoordinator(hass, entry, client)

    try:
        await state_coordinator.async_config_entry_first_refresh()
        # Measurements are optional on some models; their entities remain unavailable.
        await measurements_coordinator.async_refresh()
        entry.runtime_data = {
            "client": client,
            "state_coordinator": state_coordinator,
            "measurements_coordinator": measurements_coordinator,
        }
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await client.close()
        raise

    _LOGGER.info("WaterCryst BIOCAT integration setup completed successfully")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[WaterCrystData]) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data["client"].close()

    return unload_ok


class WaterCrystStateCoordinator(DataUpdateCoordinator):
    """Class to manage fetching WaterCryst device state data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WaterCrystClient) -> None:
        """Initialize the state coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="WaterCryst State",
            update_interval=timedelta(seconds=UPDATE_INTERVAL),
        )
        self.client = client

    async def _async_update_data(self) -> Dict[str, Any]:
        """Fetch data from API endpoint."""
        try:
            _LOGGER.debug("Fetching device state from WaterCryst API")
            # Get device state and consumption data
            state = await self.client.get_state()
            
            # Consumption endpoints are optional and can differ by device.
            for key, fetch in (
                ("daily_consumption", self.client.get_daily_consumption),
                ("total_consumption", self.client.get_total_consumption),
            ):
                try:
                    state[key] = await fetch()
                except WaterCrystAuthenticationError as err:
                    raise ConfigEntryAuthFailed from err
                except WaterCrystUnsupportedOperationError as err:
                    _LOGGER.debug("%s is not supported by this device: %s", key, err)
                    state[key] = None
                except WaterCrystAPIError as err:
                    _LOGGER.warning("Unable to fetch %s: %s", key, err)
                    state[key] = None

            return state
        except ConfigEntryAuthFailed:
            raise
        except WaterCrystAuthenticationError as err:
            raise ConfigEntryAuthFailed from err
        except WaterCrystConnectionError as err:
            _LOGGER.error("Error communicating with WaterCryst API: %s", err)
            raise UpdateFailed(f"Error communicating with API: {err}") from err
        except WaterCrystAPIError as err:
            # For setup phase, treat API errors as potentially transient
            if "empty response" in str(err).lower():
                _LOGGER.warning("Empty response from API, this may be transient: %s", err)
                raise UpdateFailed(f"API returned empty response (may be transient): {err}") from err
            else:
                _LOGGER.error("API error during state fetch: %s", err)
                raise UpdateFailed(f"API error: {err}") from err


class WaterCrystMeasurementsCoordinator(DataUpdateCoordinator):
    """Class to manage fetching WaterCryst measurements data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WaterCrystClient) -> None:
        """Initialize the measurements coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name="WaterCryst Measurements",
            update_interval=timedelta(seconds=MEASUREMENTS_UPDATE_INTERVAL),
        )
        self.client = client

    async def _async_update_data(self) -> Dict[str, Any]:
        """Fetch measurements data from API endpoint."""
        try:
            _LOGGER.debug("Fetching measurements data from WaterCryst API")
            # Use direct measurements endpoint (newer devices)
            measurements = await self.client.get_measurements_direct()
            return measurements
        except WaterCrystAuthenticationError as err:
            raise ConfigEntryAuthFailed from err
        except WaterCrystConnectionError as err:
            _LOGGER.error("Error communicating with WaterCryst API (measurements): %s", err)
            raise UpdateFailed(f"Error communicating with API: {err}") from err
        except WaterCrystAPIError as err:
            # For setup phase, treat API errors as potentially transient
            if "empty response" in str(err).lower():
                _LOGGER.warning("Empty response from measurements API, this may be transient: %s", err)
                raise UpdateFailed(f"Measurements API returned empty response (may be transient): {err}") from err
            else:
                _LOGGER.error("API error during measurements fetch: %s", err)
                raise UpdateFailed(f"Measurements API error: {err}") from err
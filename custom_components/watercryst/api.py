"""WaterCryst BIOCAT API client."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

import aiohttp
from aiohttp import ClientError, ClientTimeout

_LOGGER = logging.getLogger(__name__)

API_BASE_URL = "https://appapi.watercryst.com/v1"
API_TIMEOUT = 30


class WaterCrystAPIError(Exception):
    """Exception to indicate a general API error."""


class WaterCrystAuthenticationError(WaterCrystAPIError):
    """Exception to indicate an authentication error."""


class WaterCrystConnectionError(WaterCrystAPIError):
    """Exception to indicate a connection error."""


class WaterCrystRateLimitError(WaterCrystAPIError):
    """Exception to indicate rate limit exceeded."""


class WaterCrystUnsupportedOperationError(WaterCrystAPIError):
    """Exception to indicate that an API operation is not supported."""


class WaterCrystClient:
    """WaterCryst BIOCAT API client."""

    def __init__(self, api_key: str, session: Optional[aiohttp.ClientSession] = None):
        """Initialize the WaterCryst client."""
        self._api_key = api_key
        self._session = session
        self._close_session = False

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get aiohttp client session."""
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=ClientTimeout(total=API_TIMEOUT),
                headers={"X-API-KEY": self._api_key},
            )
            self._close_session = True
        return self._session

    async def close(self) -> None:
        """Close the client session."""
        if self._session and self._close_session:
            await self._session.close()

    async def _request(self, endpoint: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 3, allow_empty: bool = False) -> Dict[str, Any]:
        """Make a request to the WaterCryst API with retry logic for empty responses."""
        session = await self._get_session()
        url = f"{API_BASE_URL}/{endpoint.lstrip('/')}"
        
        # Always include the API key header, even when using an external session
        headers = {"X-API-KEY": self._api_key}
        
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                async with session.get(
                    url, params=params, headers=headers, timeout=ClientTimeout(total=API_TIMEOUT)
                ) as response:
                    if response.status == 200:
                        # Get response details for debugging
                        content_length = response.headers.get('content-length')
                        content_type = response.headers.get('content-type', '')
                        
                        # Read the response text first to check if it's actually empty
                        text = await response.text()
                        
                        # Log detailed information for debugging
                        _LOGGER.debug(
                            "API response for %s: status=%d, content_length=%s, content_type=%s, text_length=%d, attempt=%d", 
                            endpoint, response.status, content_length, content_type, len(text), attempt + 1
                        )
                        
                        # Check if response is truly empty
                        if not text or text.strip() == "":
                            if allow_empty:
                                return {}
                            
                            error_msg = f"API endpoint {endpoint} returned empty response (attempt {attempt + 1}/{max_retries})"
                            if attempt < max_retries - 1:
                                _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                                await asyncio.sleep(2)
                                continue
                            else:
                                raise WaterCrystAPIError(f"{error_msg} - all retries exhausted")
                        
                        # Check content type for JSON endpoints
                        if 'application/json' in content_type:
                            try:
                                return json.loads(text)
                            except json.JSONDecodeError as e:
                                error_msg = f"API endpoint {endpoint} returned invalid JSON"
                                if attempt < max_retries - 1:
                                    _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                                    await asyncio.sleep(2)
                                    continue
                                else:
                                    raise WaterCrystAPIError(f"{error_msg} - JSON decode error: {e}")
                        else:
                            # For non-JSON responses, check if they look like error messages
                            if text.lower().startswith('error') or text.lower().startswith('<!doctype'):
                                error_msg = f"API endpoint {endpoint} returned an error response"
                                if attempt < max_retries - 1:
                                    _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                                    await asyncio.sleep(2)
                                    continue
                                else:
                                    raise WaterCrystAPIError(error_msg)
                            
                            # Try to parse as JSON anyway (some endpoints may not set correct content-type)
                            try:
                                return json.loads(text)
                            except json.JSONDecodeError:
                                # If it's not JSON, return the raw text
                                return {"raw_response": text}
                    
                    elif response.status == 401:
                        raise WaterCrystAuthenticationError("Invalid API key")
                    elif response.status == 403:
                        raise WaterCrystAPIError("API endpoint is disabled")
                    elif response.status == 429:
                        raise WaterCrystRateLimitError("API rate limit exceeded")
                    elif response.status == 400:
                        raise WaterCrystUnsupportedOperationError("Operation not supported")
                    else:
                        error_msg = f"API request failed with status {response.status}"
                        if attempt < max_retries - 1 and response.status >= 500:
                            _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                            await asyncio.sleep(2)
                            continue
                        else:
                            raise WaterCrystAPIError(error_msg)
                            
            except (ClientError, TimeoutError) as err:
                last_exception = WaterCrystConnectionError(f"Connection error: {err}")
                if attempt < max_retries - 1:
                    _LOGGER.warning("Connection error on attempt %d/%d: %s - retrying in 2 seconds", attempt + 1, max_retries, err)
                    await asyncio.sleep(2)
                    continue
                else:
                    raise last_exception from err
            except WaterCrystAPIError:
                # Don't retry API errors (except the ones we handled above)
                raise
        
        # This should never be reached, but just in case
        if last_exception:
            raise last_exception
        raise WaterCrystAPIError(f"Request to {endpoint} failed after {max_retries} attempts")

    async def _request_raw(self, endpoint: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 3) -> Union[str, float]:
        """Make a request to the WaterCryst API expecting raw text/number response with retry logic."""
        session = await self._get_session()
        url = f"{API_BASE_URL}/{endpoint.lstrip('/')}"
        
        # Always include the API key header, even when using an external session
        headers = {"X-API-KEY": self._api_key}
        
        last_exception = None
        
        for attempt in range(max_retries):
            try:
                async with session.get(
                    url, params=params, headers=headers, timeout=ClientTimeout(total=API_TIMEOUT)
                ) as response:
                    if response.status == 200:
                        text = await response.text()
                        
                        _LOGGER.debug(
                            "API raw response for %s: status=%d, text_length=%d, attempt=%d",
                            endpoint, response.status, len(text), attempt + 1
                        )
                        
                        # Check if response is empty
                        if not text or text.strip() == "":
                            error_msg = f"API endpoint {endpoint} returned empty response (attempt {attempt + 1}/{max_retries})"
                            if attempt < max_retries - 1:
                                _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                                await asyncio.sleep(2)
                                continue
                            else:
                                raise WaterCrystAPIError(f"{error_msg} - all retries exhausted")
                        
                        # Try to convert to float if it's a number
                        text = text.strip()
                        try:
                            return float(text)
                        except ValueError:
                            return text
                            
                    elif response.status == 401:
                        raise WaterCrystAuthenticationError("Invalid API key")
                    elif response.status == 403:
                        raise WaterCrystAPIError("API endpoint is disabled")
                    elif response.status == 429:
                        raise WaterCrystRateLimitError("API rate limit exceeded")
                    elif response.status == 400:
                        raise WaterCrystUnsupportedOperationError("Operation not supported")
                    else:
                        error_msg = f"API request failed with status {response.status}"
                        if attempt < max_retries - 1 and response.status >= 500:
                            _LOGGER.warning("%s - retrying in 2 seconds", error_msg)
                            await asyncio.sleep(2)
                            continue
                        else:
                            raise WaterCrystAPIError(error_msg)
                            
            except (ClientError, TimeoutError) as err:
                last_exception = WaterCrystConnectionError(f"Connection error: {err}")
                if attempt < max_retries - 1:
                    _LOGGER.warning("Connection error on attempt %d/%d: %s - retrying in 2 seconds", attempt + 1, max_retries, err)
                    await asyncio.sleep(2)
                    continue
                else:
                    raise last_exception from err
            except WaterCrystAPIError:
                # Don't retry API errors (except the ones we handled above)
                raise
        
        # This should never be reached, but just in case
        if last_exception:
            raise last_exception
        raise WaterCrystAPIError(f"Raw request to {endpoint} failed after {max_retries} attempts")

    # State and measurements
    async def get_state(self) -> Dict[str, Any]:
        """Get the current device state."""
        return await self._request("state")

    async def test_connectivity(self) -> bool:
        """Test API connectivity, allowing empty responses for validation purposes."""
        try:
            # Try to get state, but allow empty responses
            await self._request("state", allow_empty=True)
            return True
        except WaterCrystAuthenticationError:
            # Re-raise authentication errors
            raise
        except WaterCrystAPIError:
            # All other errors indicate connectivity issues
            return False

    async def get_measurements_direct(self) -> Dict[str, Any]:
        """Get current measurement data directly."""
        return await self._request("measurements/direct")

    async def get_measurements_now(self) -> Dict[str, Any]:
        """Get current measurement data (legacy, via webhook)."""
        return await self._request("measurements/now")

    # Statistics
    async def get_daily_statistics_direct(self) -> Dict[str, Any]:
        """Get daily statistics directly."""
        return await self._request("statistics/daily/direct")

    async def get_daily_statistics(self) -> Dict[str, Any]:
        """Get daily statistics (legacy, via webhook)."""
        return await self._request("statistics/daily")

    async def get_daily_consumption(self) -> float:
        """Get total water consumption today in liters."""
        result = await self._request_raw("statistics/cumulative/daily")
        try:
            return float(result)
        except ValueError as err:
            raise WaterCrystAPIError("Invalid daily consumption response") from err

    async def get_total_consumption(self) -> float:
        """Get total water consumption since installation in liters."""
        result = await self._request_raw("statistics/cumulative/total")
        try:
            return float(result)
        except ValueError as err:
            raise WaterCrystAPIError("Invalid total consumption response") from err

    # Absence mode
    async def enable_absence_mode(self) -> Dict[str, Any]:
        """Enable absence mode."""
        return await self._request("absence/enable", max_retries=1, allow_empty=True)

    async def disable_absence_mode(self) -> Dict[str, Any]:
        """Disable absence mode."""
        return await self._request("absence/disable", max_retries=1, allow_empty=True)

    # Leakage protection
    async def pause_leakage_protection(self, minutes: int) -> Dict[str, Any]:
        """Pause leakage protection for specified minutes (1-4320)."""
        if not 1 <= minutes <= 4320:
            raise ValueError("Minutes must be between 1 and 4320")
        return await self._request("leakageprotection/pause", {"minutes": minutes}, max_retries=1, allow_empty=True)

    async def unpause_leakage_protection(self) -> Dict[str, Any]:
        """Unpause leakage protection."""
        return await self._request("leakageprotection/unpause", max_retries=1, allow_empty=True)

    # Water supply
    async def open_water_supply(self) -> Dict[str, Any]:
        """Open water supply."""
        return await self._request("watersupply/open", max_retries=1, allow_empty=True)

    async def close_water_supply(self) -> Dict[str, Any]:
        """Close water supply."""
        return await self._request("watersupply/close", max_retries=1, allow_empty=True)

    # Tests and maintenance
    async def start_self_test(self) -> Dict[str, Any]:
        """Start self test."""
        return await self._request("selftest", max_retries=1, allow_empty=True)

    async def start_microleakage_measurement(self) -> Dict[str, Any]:
        """Start micro-leakage measurement."""
        return await self._request("mlmeasurement/start", max_retries=1, allow_empty=True)

    async def acknowledge_event(self) -> Dict[str, Any]:
        """Acknowledge the current device event."""
        return await self._request("ackevent", max_retries=1, allow_empty=True)

    # Utility methods
    @staticmethod
    def parse_datetime(dt_string: Optional[str]) -> Optional[datetime]:
        """Parse ISO 8601 datetime string to datetime object."""
        if not dt_string:
            return None
        try:
            return datetime.fromisoformat(dt_string.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def leakage_protection_active(water_protection: Optional[Dict[str, Any]]) -> Optional[bool]:
        """Return the protection state, or None when the state is unknown."""
        if water_protection is None:
            return None
        pause_until = water_protection.get("pauseLeakageProtectionUntilUTC")
        if not pause_until:
            return True
        pause_datetime = WaterCrystClient.parse_datetime(pause_until)
        if pause_datetime is None:
            return None
        return datetime.now(pause_datetime.tzinfo) > pause_datetime

    @staticmethod
    def get_mode_name(mode_id: str) -> str:
        """Get human-readable mode name from mode ID."""
        mode_names = {
            "SU": "Start Up",
            "RS": "Rinse",
            "ST": "Self Test",
            "UD": "Firmware Update",
            "FS": "Failsafe",
            "ER": "Error Mode",
            "WO": "Water Off",
            "WT": "Water Treatment",
            "TD": "Thermal Disinfection",
            "MC": "Maintenance Cleaning",
        }
        return mode_names.get(mode_id, mode_id)

    @staticmethod
    def get_ml_state_name(ml_state: str) -> str:
        """Get human-readable microleakage state name."""
        ml_state_names = {
            "idle": "Idle",
            "running": "Running",
            "success": "No Leakage",
            "leakage": "Leakage Detected",
            "cancelled": "Cancelled",
            "failure-pressure-drop": "Pressure Drop",
            "failure-water-tap": "Water Tap Opened",
            "failure-start-pressure": "Low Start Pressure",
            "failure-unknown": "Unknown Failure",
        }
        return ml_state_names.get(ml_state, ml_state)

    @staticmethod
    def get_event_category_icon(category: str) -> str:
        """Get icon for event category."""
        icons = {
            "error": "mdi:alert-circle",
            "warning": "mdi:alert",
            "info": "mdi:information",
        }
        return icons.get(category, "mdi:information")
"""Tests for WaterCryst API request behavior."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.watercryst.api import (
    WaterCrystClient,
    WaterCrystConnectionError,
)


async def test_empty_action_response_is_successful():
    """A successful action may have no body."""
    response = MagicMock(status=200, headers={})
    response.text = AsyncMock(return_value="")
    request = MagicMock()
    request.__aenter__ = AsyncMock(return_value=response)
    request.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.get.return_value = request
    client = WaterCrystClient("secret", session)
    assert await client.pause_leakage_protection(10) == {}
    assert session.get.call_count == 1


async def test_action_timeout_is_not_retried():
    """A timed-out physical action is never sent twice."""
    request = MagicMock()
    request.__aenter__ = AsyncMock(side_effect=TimeoutError())
    request.__aexit__ = AsyncMock(return_value=None)
    session = MagicMock()
    session.get.return_value = request
    client = WaterCrystClient("secret", session)
    with pytest.raises(WaterCrystConnectionError):
        await client.close_water_supply()
    assert session.get.call_count == 1


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (None, None),
        ({}, None),
        ({"absenceModeEnabled": False}, True),
        ({"pauseLeakageProtectionUntilUTC": "invalid"}, None),
        ({"pauseLeakageProtectionUntilUTC": "2999-01-01T00:00:00Z"}, False),
        ({"pauseLeakageProtectionUntilUTC": "2000-01-01T00:00:00Z"}, True),
    ],
)
def test_leakage_protection_state(data, expected):
    """Malformed or missing protection data must not report a safe state."""
    assert WaterCrystClient.leakage_protection_active(data) is expected

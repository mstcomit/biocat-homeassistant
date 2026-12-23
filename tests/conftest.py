"""Fixtures for WaterCryst integration tests."""

from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture
def clients():
    """Provide one mocked API client per API key."""
    instances = {}

    def make_client(api_key, session):
        client = AsyncMock()
        client.get_state.return_value = {
            "online": True,
            "mode": {"id": "WT", "name": "Water Treatment"},
            "waterProtection": {},
        }
        client.get_measurements_direct.return_value = {"waterTemp": 20}
        client.get_daily_consumption.return_value = 10.0
        client.get_total_consumption.return_value = 100.0
        instances[api_key] = client
        return client

    with patch(
        "custom_components.watercryst.WaterCrystClient",
        side_effect=make_client,
    ):
        yield instances

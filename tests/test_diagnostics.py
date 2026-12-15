"""Tests for the Weather Station diagnostics."""

import json

from custom_components.pws_wslink.const import ApiMode
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion
from syrupy.filters import props

from homeassistant.core import HomeAssistant

from .conftest import TEST_PASSWORD, TEST_STATION_ID, PayloadSender


@pytest.fixture(autouse=True)
def frozen_time(freezer: FrozenDateTimeFactory) -> None:
    """Freeze the time, which dates the payload, before any access token."""
    freezer.move_to("2026-12-15 12:00:00+00:00")


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_entry_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
) -> None:
    """Test the diagnostics, which never contain the station credentials.

    The payload carries a field of a module the integration does not support,
    and two requests are rejected: one carrying the station id with a wrong
    password, and one without credentials.
    """
    await send_payload({**payload, "t12c1tem": "15.2"})
    await send_payload(payload, credentials=(TEST_STATION_ID, "wrong"))
    await send_payload(payload, credentials=None)

    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, mock_config_entry
    )

    assert diagnostics == snapshot(exclude=props("created_at", "modified_at"))
    assert diagnostics["unmapped_fields"] == ["t12c1tem"]
    assert diagnostics["rejected_requests"]["station"]["last_reason"] == (
        "wrong_password"
    )
    assert diagnostics["rejected_requests"]["unknown_station"]["last_reason"] == (
        "missing_credentials"
    )
    assert TEST_STATION_ID not in (text := json.dumps(diagnostics))
    assert TEST_PASSWORD not in text


@pytest.mark.usefixtures("init_integration")
async def test_entry_diagnostics_without_payload(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the diagnostics of a station which has not reported yet."""
    diagnostics = await get_diagnostics_for_config_entry(
        hass, hass_client, mock_config_entry
    )

    assert diagnostics["endpoint"] == "/weatherstation/updateweatherstation.php"
    assert diagnostics["last_payload"] is None
    assert diagnostics["unmapped_fields"] == []
    assert diagnostics["coordinator"]["last_payload_time"] is None

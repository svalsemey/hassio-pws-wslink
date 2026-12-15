"""Tests for the Weather Station binary sensors."""

from custom_components.pws_wslink.const import ApiMode
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import (
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import PayloadSender

LEAK = "binary_sensor.water_leak_sensor_1_water_leak"
LEAK_BATTERY = "binary_sensor.water_leak_sensor_1_battery"


@pytest.fixture
def platforms() -> list[Platform]:
    """Set up the binary sensor platform only."""
    return [Platform.BINARY_SENSOR]


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
) -> None:
    """Test the binary sensors created from a full payload and their states."""
    await send_payload(payload)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.usefixtures("init_integration")
async def test_no_entities_for_pws(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
) -> None:
    """Test that PWS stations get no binary sensor."""
    await send_payload(payload)

    assert not er.async_entries_for_config_entry(
        entity_registry, mock_config_entry.entry_id
    )


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.parametrize(
    ("flags", "leak", "battery"),
    [
        ({"t6c1wls": "1", "t6c1bat": "0"}, STATE_ON, STATE_ON),
        ({"t6c1wls": "0", "t6c1bat": "1"}, STATE_OFF, STATE_OFF),
        ({"t6c1wls": "2", "t6c1bat": "x"}, STATE_UNKNOWN, STATE_UNKNOWN),
        ({"t6c1wls": "", "t6c1bat": ""}, STATE_UNAVAILABLE, STATE_UNAVAILABLE),
    ],
    ids=["leak_low_battery", "dry_normal_battery", "unexpected", "empty"],
)
@pytest.mark.usefixtures("init_integration")
async def test_states(
    hass: HomeAssistant,
    send_payload: PayloadSender,
    flags: dict[str, str],
    leak: str,
    battery: str,
) -> None:
    """Test how the leak and battery flags map to binary sensor states."""
    await send_payload({"t6c1cn": "1", "t6c1wls": "0", "t6c1bat": "1"})

    await send_payload({"t6c1cn": "1", **flags})

    assert hass.states.get(LEAK).state == leak
    assert hass.states.get(LEAK_BATTERY).state == battery

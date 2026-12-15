"""Tests for the Weather Station sensors."""

from custom_components.pws_wslink.const import (
    LIGHTNING_DISTANCE,
    LIGHTNING_STRIKE_TIME,
    OUTSIDE_HUMIDITY,
    OUTSIDE_TEMP,
    SENSORS_TO_LOAD,
    WIND_SPEED,
    ApiMode,
)
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    mock_restore_cache,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .conftest import ENTRY_ID, PayloadSender

CHANNEL_NUMBER = "sensor.channel_1_channel_number"
HEAT_INDEX_SENSOR = "sensor.outdoor_sensor_heat_index"
INDOOR_TEMPERATURE = "sensor.base_station_temperature"
LAST_STRIKE = "sensor.lightning_sensor_lightning_last_strike_time"
# Strike time derived from the 30 minutes reported by the payload fixture.
LAST_STRIKE_TIME = "2026-12-15T11:30:00+00:00"
OUTDOOR_HUMIDITY = "sensor.outdoor_sensor_humidity"
OUTDOOR_TEMPERATURE = "sensor.outdoor_sensor_temperature"
STRIKE_DISTANCE = "sensor.lightning_sensor_lightning_distance"
WIND_CHILL = "sensor.outdoor_sensor_wind_chill"


@pytest.fixture
def platforms() -> list[Platform]:
    """Set up the sensor platform only."""
    return [Platform.SENSOR]


@pytest.fixture(autouse=True)
def frozen_time(freezer: FrozenDateTimeFactory) -> None:
    """Freeze the time, which dates the lightning strikes."""
    freezer.move_to("2026-12-15 12:00:00+00:00")


@pytest.mark.parametrize("api_mode", list(ApiMode))
@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
) -> None:
    """Test the sensors created from a full payload and their states."""
    assert (await send_payload(payload)).status == 200
    assert mock_config_entry.data[SENSORS_TO_LOAD]

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_disconnected_module(
    hass: HomeAssistant, send_payload: PayloadSender, payload: dict[str, str]
) -> None:
    """Test that the sensors of a disconnected module become unavailable."""
    await send_payload(payload)
    assert hass.states.get(OUTDOOR_TEMPERATURE).state == "18.4"

    await send_payload({**payload, "t1cn": "0"})

    assert hass.states.get(OUTDOOR_TEMPERATURE).state == STATE_UNAVAILABLE
    assert hass.states.get(INDOOR_TEMPERATURE).state == "21.8"


@pytest.mark.parametrize(
    "extra_data", [{SENSORS_TO_LOAD: [OUTSIDE_TEMP, OUTSIDE_HUMIDITY]}]
)
@pytest.mark.usefixtures("init_integration")
async def test_availability(hass: HomeAssistant, send_payload: PayloadSender) -> None:
    """Test that sensors stay available until a payload omits their sources."""
    assert hass.states.get(OUTDOOR_TEMPERATURE).state == STATE_UNKNOWN
    assert hass.states.get(HEAT_INDEX_SENSOR).state == STATE_UNKNOWN

    await send_payload({"tempf": "86.0", "humidity": ""})

    assert hass.states.get(OUTDOOR_TEMPERATURE).state == "30.0"
    assert hass.states.get(OUTDOOR_HUMIDITY).state == STATE_UNAVAILABLE
    assert hass.states.get(HEAT_INDEX_SENSOR).state == STATE_UNAVAILABLE


@pytest.mark.usefixtures("entity_registry_enabled_by_default", "init_integration")
async def test_discovery(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    send_payload: PayloadSender,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that keys reported later add their entities without a reload."""
    await send_payload({"tempf": "50.0"})
    assert hass.states.get(OUTDOOR_TEMPERATURE).state == "10.0"
    assert hass.states.get(CHANNEL_NUMBER) is None
    assert hass.states.get(WIND_CHILL) is None

    await send_payload({"tempf": "41.0", "windspeedmph": "10", "soiltempf": "50.0"})

    assert hass.states.get(CHANNEL_NUMBER).state == "1"
    assert float(hass.states.get(WIND_CHILL).state) == pytest.approx(1.6, abs=0.1)
    assert mock_config_entry.data[SENSORS_TO_LOAD] == [
        OUTSIDE_TEMP,
        WIND_SPEED,
        "ch1_temp",
    ]
    assert len(er.async_entries_for_config_entry(entity_registry, ENTRY_ID)) == 5


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.parametrize(
    "extra_data", [{SENSORS_TO_LOAD: [LIGHTNING_STRIKE_TIME, LIGHTNING_DISTANCE]}]
)
@pytest.mark.parametrize(
    ("restored", "distance"),
    [
        ([State(LAST_STRIKE, LAST_STRIKE_TIME), State(STRIKE_DISTANCE, "12")], "12"),
        ([State(LAST_STRIKE, "invalid"), State(STRIKE_DISTANCE, "12")], "8"),
        ([State(STRIKE_DISTANCE, "invalid")], "8"),
    ],
    ids=["restored", "invalid_time", "invalid_distance"],
)
async def test_lightning_restore(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
    restored: list[State],
    distance: str,
) -> None:
    """Test that a restored strike is kept while the station reports it again.

    An unreadable restored strike time is replaced by the reported strike,
    with its distance.
    """
    mock_restore_cache(hass, restored)
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    await send_payload(payload)

    assert hass.states.get(LAST_STRIKE).state == LAST_STRIKE_TIME
    assert hass.states.get(STRIKE_DISTANCE).state == distance


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_lightning_without_strike(
    hass: HomeAssistant, send_payload: PayloadSender, payload: dict[str, str]
) -> None:
    """Test that a module without any strike yet keeps its sensors available."""
    await send_payload({**payload, "t5lst": "9999", "t5lskm": ""})

    assert hass.states.get(LAST_STRIKE).state == STATE_UNKNOWN
    assert hass.states.get(STRIKE_DISTANCE).state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("api_mode", "payload", "entity_id"),
    [
        (ApiMode.PWS, {"tempf": "--"}, OUTDOOR_TEMPERATURE),
        (ApiMode.PWS, {"winddir": "N/A"}, "sensor.outdoor_sensor_bearing"),
        (ApiMode.WSLINK, {"t8cn": "1", "t8pm25": "inf"}, "sensor.pm_sensor_pm2_5"),
    ],
    ids=["placeholder", "text", "infinite"],
)
@pytest.mark.usefixtures("init_integration")
async def test_invalid_value(
    hass: HomeAssistant,
    send_payload: PayloadSender,
    payload: dict[str, str],
    entity_id: str,
) -> None:
    """Test that a value which is not a finite number gives an unknown state."""
    assert (await send_payload(payload)).status == 200

    assert hass.states.get(entity_id).state == STATE_UNKNOWN


@pytest.mark.parametrize("extra_data", [{SENSORS_TO_LOAD: ["ch1_temp"]}])
@pytest.mark.usefixtures("init_integration")
async def test_channel_number_disabled(
    hass: HomeAssistant, entity_registry: er.EntityRegistry
) -> None:
    """Test that the static channel number sensor is disabled by default."""
    assert hass.states.get(CHANNEL_NUMBER) is None
    assert (
        entity_registry.async_get(CHANNEL_NUMBER).disabled_by
        is er.RegistryEntryDisabler.INTEGRATION
    )

"""Tests for the detection of a silent weather station."""

from datetime import timedelta
import logging

from custom_components.pws_wslink.const import SENSORS_TO_LOAD
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_component import async_update_entity
from homeassistant.helpers.update_coordinator import UpdateFailed

from .conftest import PayloadSender

TEMPERATURE = "sensor.outdoor_sensor_temperature"
PAYLOAD = {"tempf": "50.0"}


@pytest.fixture(autouse=True)
def frozen_time(freezer: FrozenDateTimeFactory) -> None:
    """Freeze the time the silence of the station is measured with."""
    freezer.move_to("2026-12-15 12:00:00+00:00")


async def _async_wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, delay: timedelta
) -> None:
    """Let the given delay pass without any payload."""
    freezer.tick(delay)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.mark.usefixtures("init_integration")
async def test_silent_station(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
) -> None:
    """Test that the entities of a silent station are unavailable until it resumes.

    The silence and the recovery are each logged once.
    """
    await send_payload(PAYLOAD)

    await _async_wait(hass, freezer, timedelta(minutes=14))
    assert hass.states.get(TEMPERATURE).state == "10.0"

    with caplog.at_level(logging.INFO, logger="custom_components.pws_wslink"):
        await _async_wait(hass, freezer, timedelta(minutes=1))
        await _async_wait(hass, freezer, timedelta(minutes=15))
        assert hass.states.get(TEMPERATURE).state == STATE_UNAVAILABLE
        assert (
            caplog.text.count(
                "No data received from the weather station WS-TEST-0001 for 15 minutes"
            )
            == 1
        )
        assert isinstance(
            mock_config_entry.runtime_data.coordinator.last_exception, UpdateFailed
        )

        await send_payload(PAYLOAD)
        await send_payload(PAYLOAD)

    assert hass.states.get(TEMPERATURE).state == "10.0"
    assert caplog.text.count("Weather station WS-TEST-0001 is sending data again") == 1


@pytest.mark.parametrize(
    ("period", "silence"),
    [
        (timedelta(seconds=16), timedelta(minutes=5)),
        (timedelta(minutes=4), timedelta(minutes=12)),
        (timedelta(minutes=30), timedelta(hours=1)),
    ],
    ids=["fast", "slow", "outage"],
)
@pytest.mark.usefixtures("init_integration")
async def test_silence_follows_period(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    send_payload: PayloadSender,
    period: timedelta,
    silence: timedelta,
) -> None:
    """Test that a few payloads may be missed, within bounds, before unavailability."""
    await send_payload(PAYLOAD)
    freezer.tick(period)
    await send_payload(PAYLOAD)

    await _async_wait(hass, freezer, silence - timedelta(seconds=1))
    assert hass.states.get(TEMPERATURE).state == "10.0"

    await _async_wait(hass, freezer, timedelta(seconds=1))
    assert hass.states.get(TEMPERATURE).state == STATE_UNAVAILABLE


@pytest.mark.parametrize("extra_data", [{SENSORS_TO_LOAD: ["outside_temp"]}])
@pytest.mark.usefixtures("init_integration")
async def test_station_never_reporting(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Test that a station silent since the setup ends up unavailable."""
    assert hass.states.get(TEMPERATURE).state == STATE_UNKNOWN

    await _async_wait(hass, freezer, timedelta(minutes=15))

    assert hass.states.get(TEMPERATURE).state == STATE_UNAVAILABLE


@pytest.mark.usefixtures("init_integration")
async def test_update_requested(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, send_payload: PayloadSender
) -> None:
    """Test that an update requested while the station pushes keeps the state."""
    await send_payload(PAYLOAD)
    freezer.tick(timedelta(minutes=1))

    await async_update_entity(hass, TEMPERATURE)
    await hass.async_block_till_done()

    assert hass.states.get(TEMPERATURE).state == "10.0"

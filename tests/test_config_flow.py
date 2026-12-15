"""Tests for the Weather Station config flow."""

from typing import Any

from custom_components.pws_wslink.config_flow import CONFIRM_HTTPS
from custom_components.pws_wslink.const import (
    API_MODE,
    DOMAIN,
    SENSORS_TO_LOAD,
    STATION_ID,
    STATION_PASSWORD,
    ApiMode,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import TEST_PASSWORD, TEST_STATION_ID, entry_data

USER_INPUT = entry_data(ApiMode.WSLINK)
OTHER_STATION_ID = "WS-TEST-0002"
OTHER_PASSWORD = "0ther-Pa55word"

pytestmark = pytest.mark.usefixtures("mock_setup_entry")


@pytest.fixture(name="https")
async def https_fixture(hass: HomeAssistant) -> None:
    """Make Home Assistant reachable over HTTPS."""
    await hass.config.async_update(external_url="https://ha.example.com")


@pytest.mark.usefixtures("https")
async def test_user(hass: HomeAssistant) -> None:
    """Test adding a station, with credentials trimmed of surrounding blanks."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            **USER_INPUT,
            STATION_ID: f" {TEST_STATION_ID} ",
            STATION_PASSWORD: f"{TEST_PASSWORD}\t",
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == TEST_STATION_ID
    assert result["data"] == USER_INPUT
    assert result["options"] == {}
    assert result["result"].unique_id == TEST_STATION_ID


async def test_user_https_warning(hass: HomeAssistant) -> None:
    """Test that a station is only added once the HTTPS warning is confirmed."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "https_warning"
    assert result["errors"] is None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONFIRM_HTTPS: False}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": CONFIRM_HTTPS}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONFIRM_HTTPS: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == USER_INPUT


@pytest.mark.parametrize(
    ("user_input", "errors"),
    [
        ({STATION_ID: " "}, {STATION_ID: "valid_station_id"}),
        ({STATION_ID: "Station ID"}, {STATION_ID: "valid_station_id"}),
        ({STATION_PASSWORD: "_api-key_"}, {STATION_PASSWORD: "valid_station_password"}),
        ({STATION_PASSWORD: TEST_STATION_ID}, {"base": "valid_credentials_match"}),
    ],
    ids=["blank_id", "placeholder_id", "placeholder_password", "same_values"],
)
@pytest.mark.usefixtures("https")
async def test_user_invalid_credentials(
    hass: HomeAssistant, user_input: dict[str, Any], errors: dict[str, str]
) -> None:
    """Test that invalid credentials are refused, then corrected."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, **user_input}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a station can only be added once."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], USER_INPUT
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize("extra_data", [{SENSORS_TO_LOAD: ["outside_temp"]}])
async def test_reconfigure(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test changing the protocol, keeping the title and the discovered sensors."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, title="Garden station")
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, STATION_PASSWORD: f" {OTHER_PASSWORD} "}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {
        **USER_INPUT,
        STATION_PASSWORD: OTHER_PASSWORD,
        SENSORS_TO_LOAD: ["outside_temp"],
    }
    assert mock_config_entry.unique_id == TEST_STATION_ID
    assert mock_config_entry.title == "Garden station"


async def test_reconfigure_rename(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a new station id renames the entry."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, STATION_ID: OTHER_STATION_ID}
    )

    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[STATION_ID] == OTHER_STATION_ID
    assert mock_config_entry.unique_id == OTHER_STATION_ID
    assert mock_config_entry.title == OTHER_STATION_ID


@pytest.mark.parametrize(
    ("user_input", "errors"),
    [
        ({STATION_ID: OTHER_STATION_ID}, {STATION_ID: "duplicate_station"}),
        ({STATION_PASSWORD: "password"}, {STATION_PASSWORD: "valid_station_password"}),
    ],
    ids=["duplicate", "placeholder_password"],
)
async def test_reconfigure_invalid(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    user_input: dict[str, Any],
    errors: dict[str, str],
) -> None:
    """Test that invalid settings are refused, then corrected."""
    mock_config_entry.add_to_hass(hass)
    MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=OTHER_STATION_ID,
        data=entry_data(ApiMode.PWS, **{STATION_ID: OTHER_STATION_ID}),
    ).add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, **user_input}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, API_MODE: ApiMode.PWS}
    )
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[API_MODE] == ApiMode.PWS

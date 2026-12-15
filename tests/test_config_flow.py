"""Tests for the Weather Station config flow."""

from typing import Any

from custom_components.pws_wslink.config_flow import CONFIRM_HTTPS
from custom_components.pws_wslink.const import (
    API_MODE,
    DEV_DBG,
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

from .conftest import TEST_PASSWORD, TEST_STATION_ID, entry_options

USER_INPUT = entry_options(ApiMode.WSLINK)
OTHER_STATION_ID = "WS-TEST-0002"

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
    assert result["options"] == USER_INPUT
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
    assert result["options"] == USER_INPUT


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


@pytest.mark.parametrize(
    "extra_options", [{SENSORS_TO_LOAD: ["outside_temp"]}, {SENSORS_TO_LOAD: None}]
)
@pytest.mark.usefixtures("https")
async def test_options(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    extra_options: dict[str, Any],
) -> None:
    """Test changing the protocol, keeping the discovered sensor keys."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**USER_INPUT, DEV_DBG: True}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        **USER_INPUT,
        DEV_DBG: True,
        SENSORS_TO_LOAD: extra_options[SENSORS_TO_LOAD] or [],
    }
    assert mock_config_entry.unique_id == TEST_STATION_ID


async def test_options_rename(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a new station id renames the entry, after the HTTPS warning."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**USER_INPUT, STATION_ID: OTHER_STATION_ID}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "https_warning"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONFIRM_HTTPS: True}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[STATION_ID] == OTHER_STATION_ID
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
@pytest.mark.usefixtures("https")
async def test_options_invalid(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    user_input: dict[str, Any],
    errors: dict[str, str],
) -> None:
    """Test that invalid options are refused, then corrected."""
    mock_config_entry.add_to_hass(hass)
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=OTHER_STATION_ID,
        options=entry_options(ApiMode.PWS, **{STATION_ID: OTHER_STATION_ID}),
    ).add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**USER_INPUT, **user_input}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**USER_INPUT, API_MODE: ApiMode.PWS}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[API_MODE] == ApiMode.PWS

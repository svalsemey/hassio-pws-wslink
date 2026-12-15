"""Fixtures for the Weather Station tests.

The station is simulated at the HTTP level: payloads are pushed to the real
endpoints of the integration through the Home Assistant HTTP server, so the
router, the authentication and the coordinator run as in production.
"""

from collections.abc import AsyncGenerator, Awaitable, Generator, Mapping
from typing import Any, Final, Protocol
from unittest.mock import AsyncMock, patch

from aiohttp import ClientResponse
from aiohttp.test_utils import TestClient
from custom_components.pws_wslink import _PLATFORMS as _INTEGRATION_PLATFORMS
from custom_components.pws_wslink.const import (
    API_MODE,
    CREDENTIAL_FIELDS_BY_MODE,
    DEV_DBG,
    DOMAIN,
    STATION_ID,
    STATION_PASSWORD,
    URI_API_PWS,
    URI_API_WSLINK,
    ApiMode,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry, load_json_object_fixture
from pytest_homeassistant.typing import ClientSessionGenerator

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

# Credentials of the simulated station, never those of a real one.
TEST_STATION_ID: Final = "WS-TEST-0001"
TEST_PASSWORD: Final = "t3st-Pa55word"

# Fixed entry id, so the unique ids in the snapshots stay stable.
ENTRY_ID: Final = "01KCWEATHERSTATIONTEST0001"

# Endpoint and payload fixture of each protocol.
ENDPOINTS: Final = {ApiMode.PWS: URI_API_PWS, ApiMode.WSLINK: URI_API_WSLINK}
PAYLOAD_FIXTURES: Final = {
    ApiMode.PWS: "pws_payload.json",
    ApiMode.WSLINK: "wslink_payload.json",
}


def entry_options(api_mode: ApiMode, **overrides: Any) -> dict[str, Any]:
    """Return the options of the test station, as stored by the config flow."""
    return {
        STATION_ID: TEST_STATION_ID,
        STATION_PASSWORD: TEST_PASSWORD,
        API_MODE: api_mode,
        DEV_DBG: False,
        **overrides,
    }


class PayloadSender(Protocol):
    """Push one payload to an endpoint of the integration."""

    def __call__(
        self,
        payload: Mapping[str, str],
        *,
        api_mode: ApiMode | None = None,
        credentials: tuple[str, str] | None = (TEST_STATION_ID, TEST_PASSWORD),
        method: str = "get",
    ) -> Awaitable[ClientResponse]:
        """Send the payload, signed with the credentials unless they are None."""


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from the custom_components folder."""


@pytest.fixture(name="api_mode")
def api_mode_fixture() -> ApiMode:
    """Return the protocol of the test station."""
    return ApiMode.PWS


@pytest.fixture(name="extra_options")
def extra_options_fixture() -> dict[str, Any]:
    """Return the options added to those of the test station."""
    return {}


@pytest.fixture(name="mock_config_entry")
def mock_config_entry_fixture(
    api_mode: ApiMode, extra_options: dict[str, Any]
) -> MockConfigEntry:
    """Return the config entry of the test station."""
    return MockConfigEntry(
        domain=DOMAIN,
        version=2,
        entry_id=ENTRY_ID,
        unique_id=TEST_STATION_ID,
        title=TEST_STATION_ID,
        data=entry_options(api_mode),
        options=entry_options(api_mode, **extra_options),
    )


@pytest.fixture(name="payload")
def payload_fixture(api_mode: ApiMode) -> dict[str, str]:
    """Return the full payload pushed by the test station."""
    return load_json_object_fixture(PAYLOAD_FIXTURES[api_mode])


@pytest.fixture(name="platforms")
def platforms_fixture() -> list[Platform]:
    """Return the platforms set up by init_integration."""
    return list(_INTEGRATION_PLATFORMS)


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, platforms: list[Platform]
) -> AsyncGenerator[MockConfigEntry]:
    """Set up the test station with the requested platforms."""
    mock_config_entry.add_to_hass(hass)
    with patch("custom_components.pws_wslink._PLATFORMS", platforms):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()
        yield mock_config_entry


@pytest.fixture(name="send_payload")
def send_payload_fixture(
    hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator, api_mode: ApiMode
) -> PayloadSender:
    """Return a function pushing a payload as the station does.

    The HTTP client is created on first use, once the integration has set up
    the HTTP server.
    """
    clients: list[TestClient] = []
    station_mode = api_mode

    async def _async_send(
        payload: Mapping[str, str],
        *,
        api_mode: ApiMode | None = None,
        credentials: tuple[str, str] | None = (TEST_STATION_ID, TEST_PASSWORD),
        method: str = "get",
    ) -> ClientResponse:
        """Send the payload and wait for the resulting updates."""
        mode = api_mode or station_mode
        if not clients:
            clients.append(await hass_client_no_auth())
        data = {
            **payload,
            **(
                dict(zip(CREDENTIAL_FIELDS_BY_MODE[mode], credentials, strict=True))
                if credentials
                else {}
            ),
        }
        response = await (
            clients[0].get(ENDPOINTS[mode], params=data)
            if method == "get"
            else clients[0].post(ENDPOINTS[mode], data=data)
        )
        await hass.async_block_till_done()
        return response

    return _async_send


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Prevent the config entry from being set up."""
    with patch(
        "custom_components.pws_wslink.async_setup_entry", return_value=None
    ) as mock_setup:
        yield mock_setup

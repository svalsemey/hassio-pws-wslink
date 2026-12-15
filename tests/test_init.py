"""Tests for the Weather Station setup, routing and discovery."""

import logging
from typing import Any
from unittest.mock import patch

from aiohttp import FormData
from custom_components.pws_wslink.const import (
    DOMAIN,
    INDOOR_TEMP,
    MANUFACTURER,
    SENSORS_TO_LOAD,
    STATION_ID,
    STATION_PASSWORD,
    URI_API_PWS,
    ApiMode,
    RejectionReason,
)
from custom_components.pws_wslink.routes import DATA_ROUTER
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import ClientSessionGenerator, WebSocketGenerator

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

from .conftest import (
    ENDPOINTS,
    ENTRY_ID,
    TEST_PASSWORD,
    TEST_STATION_ID,
    PayloadSender,
    entry_data,
)

OTHER_STATION_ID = "WS-TEST-0002"
OTHER_PASSWORD = "0ther-Pa55word"
CHANNEL_KEYS = ["ch1_temp", "ch1_humidity", "ch2_temp", "ch2_humidity"]
NOTIFICATION_ID = f"{DOMAIN}_new_modules_{ENTRY_ID}"
# Developer log option of earlier versions, dropped by the migration.
LEGACY_DEV_DEBUG = "dev_debug_checkbox"


@pytest.fixture
def platforms() -> list[Platform]:
    """Set up the sensor platform only."""
    return [Platform.SENSOR]


async def test_setup_and_unload(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
) -> None:
    """Test the setup of a station, its hub device and its unload."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED

    hub = device_registry.async_get(mock_config_entry.runtime_data.hub_device_id)
    assert hub is not None
    assert hub.manufacturer == MANUFACTURER
    assert hub.serial_number == TEST_STATION_ID
    assert hub.entry_type is dr.DeviceEntryType.SERVICE
    assert (await send_payload({"indoortempf": "68"})).status == 200

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED
    assert (await send_payload({"indoortempf": "68"})).status == 401


async def test_views_unavailable(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the setup is retried when the endpoints cannot be registered."""
    mock_config_entry.add_to_hass(hass)
    with patch(
        "custom_components.pws_wslink.PwsWslinkRouter.async_register_views",
        side_effect=RuntimeError("router frozen"),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    assert mock_config_entry.reason == (
        "The weather station endpoints could not be registered: router frozen"
    )


@pytest.mark.parametrize(
    ("version", "data", "options", "expected"),
    [
        (
            1,
            {"API_ID": TEST_STATION_ID, "API_KEY": TEST_PASSWORD},
            {"API_ID": TEST_STATION_ID, "API_KEY": TEST_PASSWORD},
            entry_data(ApiMode.PWS),
        ),
        (
            2,
            entry_data(ApiMode.PWS, **{STATION_PASSWORD: "creation-password"}),
            entry_data(
                ApiMode.WSLINK,
                **{SENSORS_TO_LOAD: [INDOOR_TEMP], LEGACY_DEV_DEBUG: True},
            ),
            entry_data(ApiMode.WSLINK, **{SENSORS_TO_LOAD: [INDOOR_TEMP]}),
        ),
    ],
    ids=["v1", "v2"],
)
async def test_migrate(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    version: int,
    data: dict[str, Any],
    options: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    """Test the migration of entries written by earlier versions.

    The latest settings, kept in the options up to version 2, become the
    data, and the developer log option is dropped.
    """
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=version,
        unique_id=DOMAIN if version == 1 else TEST_STATION_ID,
        data=data,
        options=options,
    )
    entry.add_to_hass(hass)
    legacy_entity = entity_registry.async_get_or_create(
        Platform.SENSOR, DOMAIN, INDOOR_TEMP, config_entry=entry
    )
    migrated_entity = entity_registry.async_get_or_create(
        Platform.SENSOR, DOMAIN, f"{entry.entry_id}_outside_temp", config_entry=entry
    )

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == 3
    assert entry.unique_id == TEST_STATION_ID
    assert entry.data == expected
    assert entry.options == {}
    assert (
        entity_registry.async_get(legacy_entity.entity_id).unique_id
        == f"{entry.entry_id}_{INDOOR_TEMP}"
    )
    assert (
        entity_registry.async_get(migrated_entity.entity_id).unique_id
        == f"{entry.entry_id}_outside_temp"
    )


async def test_migrate_from_future_version(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that an entry of a newer integration version is not loaded."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(mock_config_entry, version=4)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.MIGRATION_ERROR


@pytest.mark.usefixtures("init_integration")
async def test_reconfigure_reloads(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
) -> None:
    """Test that the station is served with its new settings once reconfigured."""
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        entry_data(ApiMode.WSLINK, **{STATION_PASSWORD: OTHER_PASSWORD}),
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"

    assert (await send_payload({"indoortempf": "68"})).status == 401
    response = await send_payload(
        {"intem": "21.0"},
        api_mode=ApiMode.WSLINK,
        credentials=(TEST_STATION_ID, OTHER_PASSWORD),
    )

    assert response.status == 200
    assert mock_config_entry.runtime_data.coordinator.data == {INDOOR_TEMP: "21.0"}


@pytest.mark.parametrize("extra_data", [{SENSORS_TO_LOAD: CHANNEL_KEYS}])
@pytest.mark.usefixtures("init_integration")
async def test_remove_module_device(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    device_registry: dr.DeviceRegistry,
    entity_registry: er.EntityRegistry,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
) -> None:
    """Test that a removed module comes back once the station reports it again."""
    assert await async_setup_component(hass, "config", {})
    channel = device_registry.async_get_device_by_identifier(
        (DOMAIN, f"{ENTRY_ID}_t234c1"), ENTRY_ID
    )
    assert channel is not None
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": ENTRY_ID,
            "device_id": channel.id,
        }
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()

    assert mock_config_entry.data[SENSORS_TO_LOAD] == CHANNEL_KEYS[2:]
    assert hass.states.get("sensor.channel_1_temperature") is None
    assert hass.states.get("sensor.channel_2_temperature") is not None

    await send_payload({"soiltempf": "50.0"})

    assert hass.states.get("sensor.channel_1_temperature").state == "10.0"
    assert entity_registry.async_get("sensor.channel_1_temperature") is not None


@pytest.mark.usefixtures("init_integration")
async def test_remove_hub_device_without_keys(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that removing a module without any active key changes no option."""
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)

    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": ENTRY_ID,
            "device_id": mock_config_entry.runtime_data.hub_device_id,
        }
    )

    assert (await client.receive_json())["success"]
    assert SENSORS_TO_LOAD not in mock_config_entry.data


async def test_multiple_stations(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
) -> None:
    """Test that each payload reaches the station its credentials belong to."""
    other = MockConfigEntry(
        domain=DOMAIN,
        version=3,
        unique_id=OTHER_STATION_ID,
        data=entry_data(
            ApiMode.WSLINK,
            **{STATION_ID: OTHER_STATION_ID, STATION_PASSWORD: OTHER_PASSWORD},
        ),
    )
    for entry in (mock_config_entry, other):
        entry.add_to_hass(hass)
        await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await send_payload({"indoortempf": "68"})
    await send_payload(
        {"intem": "21.0"},
        api_mode=ApiMode.WSLINK,
        credentials=(OTHER_STATION_ID, OTHER_PASSWORD),
    )

    assert mock_config_entry.runtime_data.coordinator.data == {INDOOR_TEMP: "68"}
    assert other.runtime_data.coordinator.data == {INDOOR_TEMP: "21.0"}


@pytest.mark.parametrize(
    ("api_mode_sent", "credentials", "reason", "attributed"),
    [
        (
            ApiMode.PWS,
            (TEST_STATION_ID, "wrong"),
            RejectionReason.WRONG_PASSWORD,
            True,
        ),
        (
            ApiMode.WSLINK,
            (TEST_STATION_ID, TEST_PASSWORD),
            RejectionReason.WRONG_PROTOCOL,
            True,
        ),
        (
            ApiMode.PWS,
            (OTHER_STATION_ID, TEST_PASSWORD),
            RejectionReason.UNKNOWN_STATION,
            False,
        ),
        (ApiMode.PWS, None, RejectionReason.MISSING_CREDENTIALS, False),
    ],
    ids=["wrong_password", "wrong_protocol", "unknown_station", "missing"],
)
@pytest.mark.usefixtures("init_integration")
async def test_unauthorized(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    api_mode_sent: ApiMode,
    credentials: tuple[str, str] | None,
    reason: RejectionReason,
    attributed: bool,
) -> None:
    """Test that rejected payloads are counted with their reason.

    Those carrying the id of the station are counted by the station, the
    others by the router, and none reaches the coordinator.
    """
    coordinator = mock_config_entry.runtime_data.coordinator
    router = hass.data[DATA_ROUTER]

    for _ in range(2):
        response = await send_payload(
            {"indoortempf": "68"}, api_mode=api_mode_sent, credentials=credentials
        )
        assert response.status == 401

    rejected, other = (
        (coordinator.rejected, router.unattributed)
        if attributed
        else (router.unattributed, coordinator.rejected)
    )
    assert rejected.count == 2
    assert rejected.last_reason is reason
    assert rejected.last_endpoint == ENDPOINTS[api_mode_sent]
    assert other.count == 0
    assert coordinator.data is None
    assert f"request on {ENDPOINTS[api_mode_sent]} ({reason})" in caplog.text


@pytest.mark.usefixtures("init_integration")
async def test_form_payload(
    mock_config_entry: MockConfigEntry, send_payload: PayloadSender
) -> None:
    """Test that a payload pushed as a form body is accepted."""
    assert (await send_payload({"indoortempf": "68"}, method="post")).status == 200
    assert mock_config_entry.runtime_data.coordinator.data == {INDOOR_TEMP: "68"}


@pytest.mark.usefixtures("init_integration")
async def test_file_credentials(
    hass_client_no_auth: ClientSessionGenerator, mock_config_entry: MockConfigEntry
) -> None:
    """Test that credentials sent as file uploads are rejected."""
    client = await hass_client_no_auth()
    form = FormData()
    form.add_field("ID", TEST_STATION_ID.encode(), filename="id.txt")
    form.add_field("PASSWORD", TEST_PASSWORD.encode(), filename="password.txt")

    assert (await client.post(URI_API_PWS, data=form)).status == 401
    assert mock_config_entry.runtime_data.coordinator.data is None


@pytest.mark.usefixtures("init_integration")
async def test_debug_log(
    caplog: pytest.LogCaptureFixture, send_payload: PayloadSender
) -> None:
    """Test that the payloads logged for debugging never contain credentials."""
    with caplog.at_level(logging.DEBUG, logger="custom_components.pws_wslink"):
        await send_payload({"indoortempf": "68"})

    messages = [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.pws_wslink")
    ]
    assert "Payload received by WS-TEST-0001: {'indoortempf': '68'}" in messages
    assert not any(TEST_PASSWORD in message for message in messages)


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_new_modules_notification(
    hass: HomeAssistant, send_payload: PayloadSender, payload: dict[str, str]
) -> None:
    """Test that newly detected modules are announced once, by their names."""
    await send_payload({"intem": "21.0", "t6c2cn": "1", "t6c2wls": "0"})

    notifications = persistent_notification._async_get_or_create_notifications(hass)
    assert notifications[NOTIFICATION_ID]["title"] == (
        "New Weather Station modules detected"
    )
    assert notifications[NOTIFICATION_ID]["message"] == (
        "The following modules were detected and added:\n\n"
        "Base station\nWater leak sensor 2"
    )

    persistent_notification.async_dismiss(hass, NOTIFICATION_ID)
    # A new key of a known module reveals no new module.
    await send_payload({"intem": "22.0", "inhum": "40", "t6c2cn": "1", "t6c2wls": "1"})

    assert NOTIFICATION_ID not in (
        persistent_notification._async_get_or_create_notifications(hass)
    )


@pytest.mark.parametrize("api_mode", [ApiMode.WSLINK])
@pytest.mark.usefixtures("init_integration")
async def test_module_devices(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    send_payload: PayloadSender,
    payload: dict[str, str],
) -> None:
    """Test that every module device is linked to the hub by its device id.

    The device registry reports integrations still linking devices with the
    deprecated via_device identifier.
    """
    await send_payload(payload)

    hub_id = mock_config_entry.runtime_data.hub_device_id
    modules = [
        device
        for device in dr.async_entries_for_config_entry(device_registry, ENTRY_ID)
        if device.id != hub_id
    ]
    assert len(modules) == 9
    assert {device.via_device_id for device in modules} == {hub_id}
    assert "via_device" not in caplog.text

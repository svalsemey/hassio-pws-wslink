"""Coordinator holding the latest payload pushed by one weather station.

Stations push their readings to the HTTP views of routes.py, which hand every
authenticated payload to the coordinator of the config entry it belongs to.
The coordinator remaps the payload to sensor keys, stabilizes the lightning
values, records newly reported keys in the entry data so the platforms create
their entities, and publishes the result to the entities. The last payload
received, without the station credentials, is kept with its time for the
diagnostics and logged at debug level.

The coordinator never polls the station. Its update interval is the silence
tolerated from the station instead: every payload postpones the next refresh,
so a refresh only runs once the station stopped pushing, and fails, making the
entities unavailable until the next payload. A station pushes at a fixed
period, learned from the gap between its last two payloads, and is deemed
silent once it missed a few of them in a row. Before the first payload after a
start or a reload, the data stays None, which the entities use to stay
available while the station has not reported yet.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from hmac import compare_digest
import logging
from typing import Any, Final, override

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_MODE,
    DOMAIN,
    SENSORS_TO_LOAD,
    STATION_ID,
    STATION_PASSWORD,
    ApiMode,
)
from .device_map import module_for_key, module_metadata
from .helpers import (
    anonymize,
    loaded_sensors,
    remap_items_pws,
    remap_items_wslink,
    signal_keys_changed,
    translated_notification,
    translations,
)
from .lightning import LightningTracker
from .routes import PwsWslinkRejectedRequests

_LOGGER = logging.getLogger(__name__)

# Payloads missed in a row before a station is deemed silent, so that a single
# lost payload never makes the entities unavailable.
_MISSED_PAYLOADS: Final = 3

# Bounds of the silence tolerated: fast stations ride out short network
# outages, and the delay learned from the gap of a long outage stays bounded.
_MIN_SILENCE: Final = timedelta(minutes=5)
_MAX_SILENCE: Final = timedelta(hours=1)

# Silence tolerated until two payloads reveal the period of the station.
_DEFAULT_SILENCE: Final = timedelta(minutes=15)


@dataclass(frozen=True, slots=True, kw_only=True)
class PwsWslinkRuntimeData:
    """Objects shared by the platforms of one weather station."""

    coordinator: PwsWslinkCoordinator
    hub_device_id: str


type PwsWslinkConfigEntry = ConfigEntry[PwsWslinkRuntimeData]


def _secret_matches(received: str, expected: str) -> bool:
    """Compare one received credential with the stored one in constant time."""
    return compare_digest(received.encode(), expected.encode())


class PwsWslinkCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Publish the payloads pushed by one weather station."""

    config_entry: PwsWslinkConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: PwsWslinkConfigEntry) -> None:
        """Initialize the coordinator of one station."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=_DEFAULT_SILENCE,
        )
        self.silence_delay = _DEFAULT_SILENCE
        # The silence of a station which never reported counts from the setup.
        self._started = dt_util.utcnow()
        # Changing the protocol reconfigures the entry, which reloads it.
        self.api_mode = ApiMode(config_entry.data[API_MODE])
        # Shared by the strike time and distance entities of this station.
        self.lightning = LightningTracker()
        self.last_payload: dict[str, Any] | None = None
        self.last_payload_time: datetime | None = None
        # Requests carrying the station id, rejected by the router.
        self.rejected = PwsWslinkRejectedRequests()

    def match_credentials(
        self, station_id: str, station_password: str
    ) -> tuple[bool, bool]:
        """Return whether the station id and the password match those of the station.

        Both are always compared in constant time, so the response time
        reveals neither whether the station id matched nor the password.
        """
        data = self.config_entry.data
        return (
            _secret_matches(station_id, data[STATION_ID]),
            _secret_matches(station_password, data[STATION_PASSWORD]),
        )

    async def _async_notify_new_modules(
        self, new_keys: set[str], known_keys: list[str]
    ) -> None:
        """Notify the user about the station modules revealed by new sensor keys.

        Modules are named with the device labels of the translations, so the
        notification matches what the device page shows.
        """
        if not (
            new_modules := {module_for_key(key) for key in new_keys}
            - {module_for_key(key) for key in known_keys}
        ):
            return

        labels: list[str] = []
        for module in new_modules:
            _, translation_key, placeholders = module_metadata(module)
            label = await translations(
                self.hass, DOMAIN, translation_key, "device", key="name"
            )
            labels.append(
                (label.format(**placeholders) if placeholders else label)
                if label
                else module
            )

        await translated_notification(
            self.hass,
            "new_modules",
            {"modules": "\n".join(sorted(labels))},
            f"{DOMAIN}_new_modules_{self.config_entry.entry_id}",
        )

    @override
    async def _async_update_data(self) -> dict[str, Any]:
        """Return the current data, or fail once the station stopped pushing.

        Every payload postpones this refresh by the silence delay, so it only
        runs on its own once the station is silent, or when an update of an
        entity is requested.
        """
        if (
            silence := dt_util.utcnow() - (self.last_payload_time or self._started)
        ) < self.silence_delay:
            return self.data
        raise UpdateFailed(
            translation_domain=DOMAIN,
            translation_key="station_silent",
            translation_placeholders={
                "station": self.config_entry.title,
                "minutes": str(int(silence.total_seconds() // 60)),
            },
        )

    async def async_handle_payload(self, data: Mapping[str, Any]) -> None:
        """Process one authenticated payload coming from this station."""
        now = dt_util.utcnow()
        if self.last_payload_time is not None:
            self.update_interval = self.silence_delay = min(
                max((now - self.last_payload_time) * _MISSED_PAYLOADS, _MIN_SILENCE),
                _MAX_SILENCE,
            )
        if not self.last_update_success:
            _LOGGER.info(
                "Weather station %s is sending data again", self.config_entry.title
            )
        self.last_payload = anonymize(data)
        self.last_payload_time = now
        _LOGGER.debug(
            "Payload received by %s: %s", self.config_entry.title, self.last_payload
        )
        items = (
            remap_items_wslink(data)
            if self.api_mode is ApiMode.WSLINK
            else remap_items_pws(data)
        )
        self.lightning.apply(items)

        loaded = loaded_sensors(self.config_entry)
        # New keys are appended in payload order, after those already loaded.
        if (merged := list(dict.fromkeys([*loaded, *items]))) != loaded:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**self.config_entry.data, SENSORS_TO_LOAD: merged},
            )

        self.async_set_updated_data(items)

        if new_keys := set(merged) - set(loaded):
            # Discoveries are published once the data is available, so the
            # entities created by the platforms expose their value right away.
            async_dispatcher_send(self.hass, signal_keys_changed(self.config_entry))
            await self._async_notify_new_modules(new_keys, loaded)

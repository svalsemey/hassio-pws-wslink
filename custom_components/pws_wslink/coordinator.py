"""Coordinator holding the latest payload pushed by one weather station.

Stations push their readings to the HTTP views of routes.py, which hand every
authenticated payload to the coordinator of the config entry it belongs to.
The coordinator remaps the payload to sensor keys, stabilizes the lightning
values, records newly reported keys in the entry options so the platforms
create their entities, and publishes the result to the entities.

The coordinator never polls: it has no update interval and its data stays
None until the first payload after a start or a reload, which the entities use
to stay available while the station has not reported yet.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from hmac import compare_digest
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    API_MODE,
    DEV_DBG,
    DOMAIN,
    RELOAD_OPTIONS,
    SENSORS_TO_LOAD,
    STATION_ID,
    STATION_PASSWORD,
    ApiMode,
)
from .device_map import module_for_key, module_metadata
from .helpers import (
    anonymize,
    check_disabled,
    loaded_sensors,
    remap_items_pws,
    remap_items_wslink,
    signal_keys_changed,
    translated_notification,
    translations,
)
from .lightning import LightningTracker

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class PwsWslinkRuntimeData:
    """Objects shared by the platforms of one weather station."""

    coordinator: PwsWslinkCoordinator
    hub_device_id: str


type PwsWslinkConfigEntry = ConfigEntry[PwsWslinkRuntimeData]


def _secret_matches(received: Any, expected: Any) -> bool:
    """Compare one received credential with the stored one in constant time."""
    return compare_digest(str(received).encode(), str(expected or "").encode())


class PwsWslinkCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Publish the payloads pushed by one weather station."""

    config_entry: PwsWslinkConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: PwsWslinkConfigEntry) -> None:
        """Initialize the coordinator of one station."""
        super().__init__(hass, _LOGGER, config_entry=config_entry, name=DOMAIN)
        # Options read while setting up, compared later to decide on a reload.
        self._setup_options = {
            key: config_entry.options.get(key) for key in RELOAD_OPTIONS
        }
        # Shared by the strike time and distance entities of this station.
        self.lightning = LightningTracker()

    @property
    def api_mode(self) -> ApiMode:
        """Return the protocol this station is configured to use."""
        return ApiMode(self.config_entry.options.get(API_MODE, ApiMode.PWS))

    def reload_required(self) -> bool:
        """Return True when an option only read at setup time has changed."""
        return any(
            value != self.config_entry.options.get(key)
            for key, value in self._setup_options.items()
        )

    def credentials_match(self, station_id: str, station_password: str) -> bool:
        """Compare the payload credentials with the station ones.

        Both comparisons are always evaluated (bitwise `&` instead of `and`)
        so that no timing information about the station id leaks.
        """
        options = self.config_entry.options
        return _secret_matches(station_id, options.get(STATION_ID)) & _secret_matches(
            station_password, options.get(STATION_PASSWORD)
        )

    async def _async_notify_new_modules(
        self, new_keys: set[str], known_keys: list[str]
    ) -> None:
        """Notify the user about the station modules revealed by new sensor keys.

        Modules are named with the device labels of strings.json, so the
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
            DOMAIN,
            "new_modules",
            {"modules": "\n".join(sorted(labels))},
            f"{DOMAIN}_new_modules_{self.config_entry.entry_id}",
        )

    async def async_handle_payload(self, data: Mapping[str, Any]) -> None:
        """Process one authenticated payload coming from this station."""
        items = (
            remap_items_wslink(data)
            if self.api_mode is ApiMode.WSLINK
            else remap_items_pws(data)
        )
        self.lightning.apply(items)

        loaded = loaded_sensors(self.config_entry)
        if (
            merged := list(
                dict.fromkeys(
                    [*loaded, *(check_disabled(items, self.config_entry) or [])]
                )
            )
        ) != loaded:
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                options={**self.config_entry.options, SENSORS_TO_LOAD: merged},
            )

        self.async_set_updated_data(items)

        if new_keys := set(merged) - set(loaded):
            # Discoveries are published once the data is available, so the
            # entities created by the platforms expose their value right away.
            async_dispatcher_send(self.hass, signal_keys_changed(self.config_entry))
            await self._async_notify_new_modules(new_keys, loaded)

        if self.config_entry.options.get(DEV_DBG):
            _LOGGER.info("Dev log for %s: %s", self.config_entry.title, anonymize(data))

"""Weather Station integration for PWS and WSLink stations pushing locally.

Each config entry describes one station, identified by its station id. Every
station pushes to the same HTTP endpoints, registered once with a router that
lives as long as Home Assistant; a loaded entry registers its coordinator to
the router, which hands it the payloads authenticated with its credentials.

Entities are created on demand: the coordinator records the sensor keys a
station reports in the entry options and signals the platforms, so options
change continuously while the entry runs. The entry is therefore only reloaded
when an option read at setup time changes.
"""

from typing import Final

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN, SENSORS_TO_LOAD, STATION_ID, STATION_PASSWORD
from .coordinator import (
    PwsWslinkConfigEntry,
    PwsWslinkCoordinator,
    PwsWslinkRuntimeData,
)
from .device_map import hub_device_info, module_for_key
from .helpers import loaded_sensors, signal_keys_changed
from .routes import PwsWslinkRouter

# Platforms forwarded for every station.
_PLATFORMS: Final = (Platform.BINARY_SENSOR, Platform.SENSOR)

# Router shared by every station, created with the HTTP views it serves.
_DATA_ROUTER: Final = HassKey[PwsWslinkRouter](f"{DOMAIN}_router")

# Config entry version written by the current config flow.
_ENTRY_VERSION: Final = 2

# Credential option keys used before they were renamed after the station wording.
_RENAMED_OPTIONS: Final = {"API_ID": STATION_ID, "API_KEY": STATION_PASSWORD}


def _async_router(hass: HomeAssistant) -> PwsWslinkRouter:
    """Return the shared router, registering the HTTP views on first use."""
    if (router := hass.data.get(_DATA_ROUTER)) is None:
        router = PwsWslinkRouter()
        try:
            router.async_register_views(hass)
        except RuntimeError as err:
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="views_unavailable",
                translation_placeholders={"error": str(err)},
            ) from err
        hass.data[_DATA_ROUTER] = router
    return router


async def _async_update_listener(
    hass: HomeAssistant, entry: PwsWslinkConfigEntry
) -> None:
    """Reload the entry only when an option read at setup time has changed.

    Sensor discovery rewrites the options from inside the HTTP handler, so
    reloading unconditionally would tear down the coordinator while it is still
    serving the request.
    """
    if entry.runtime_data.coordinator.reload_required():
        hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: PwsWslinkConfigEntry) -> None:
    """Migrate an entry created before multi-station support.

    Entity unique ids used to be bare sensor keys, which would collide as soon
    as a second station is configured, the entry unique id was the domain itself
    instead of the station id, and credentials were stored under API oriented
    keys.
    """
    if entry.version > _ENTRY_VERSION:
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unsupported_version",
            translation_placeholders={"version": str(entry.version)},
        )
    if entry.version == _ENTRY_VERSION:
        return

    ent_reg = er.async_get(hass)
    prefix = f"{entry.entry_id}_"
    for reg_entry in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if not reg_entry.unique_id.startswith(prefix):
            ent_reg.async_update_entity(
                reg_entry.entity_id, new_unique_id=f"{prefix}{reg_entry.unique_id}"
            )

    data = {_RENAMED_OPTIONS.get(key, key): value for key, value in entry.data.items()}
    options = {
        _RENAMED_OPTIONS.get(key, key): value for key, value in entry.options.items()
    }
    hass.config_entries.async_update_entry(
        entry,
        version=_ENTRY_VERSION,
        unique_id=options.get(STATION_ID) or data.get(STATION_ID),
        data=data,
        options=options,
    )


async def async_setup_entry(hass: HomeAssistant, entry: PwsWslinkConfigEntry) -> None:
    """Set up the config entry of one weather station."""
    coordinator = PwsWslinkCoordinator(hass, entry)
    # The hub is registered first, so module devices can be linked to it.
    entry.runtime_data = PwsWslinkRuntimeData(
        coordinator=coordinator,
        hub_device_id=dr.async_get(hass)
        .async_get_or_create_from_info(
            config_entry_id=entry.entry_id, device_info=hub_device_info(entry)
        )
        .id,
    )
    entry.async_on_unload(
        _async_router(hass).async_register(entry.entry_id, coordinator)
    )

    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))


async def async_unload_entry(hass: HomeAssistant, entry: PwsWslinkConfigEntry) -> None:
    """Unload a config entry, leaving the other stations untouched.

    The coordinator leaves the router through its unload callback.
    """
    await hass.config_entries.async_unload_platforms_or_raise(entry, _PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant,
    config_entry: PwsWslinkConfigEntry,
    device_entry: dr.DeviceEntry,
) -> bool:
    """Let the user delete a module from its Home Assistant device page.

    The sensor keys of the module are dropped from the entry, so the device and
    its entities are only recreated once the station sends that module again.
    """
    prefix = f"{config_entry.entry_id}_"
    modules = {
        identifier.removeprefix(prefix)
        for domain, identifier in device_entry.identifiers
        if domain == DOMAIN and identifier.startswith(prefix)
    }

    loaded = loaded_sensors(config_entry)
    if (
        remaining := [key for key in loaded if module_for_key(key) not in modules]
    ) != loaded:
        hass.config_entries.async_update_entry(
            config_entry, options={**config_entry.options, SENSORS_TO_LOAD: remaining}
        )
        async_dispatcher_send(hass, signal_keys_changed(config_entry))

    return True

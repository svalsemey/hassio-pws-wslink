"""Base entity shared by the Weather Station platforms.

Every entity reads one key of the payload published by the coordinator and is
attached to the device of the station module owning that key. Entities copy
their state into `_attr_*` attributes when they are created and on every
coordinator update.

Availability is bootstrap safe: until the first payload after a start or a
reload the coordinator holds no data and entities stay available, then they
follow the presence of their source values in the latest payload. Whatever the
payload, entities are unavailable while the coordinator deems the station
silent.

Entities are created on demand, as soon as the station reports their key, so
the platforms add them through async_track_entities, which follows the
discovery signal of the config entry.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any, override

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import PwsWslinkConfigEntry, PwsWslinkCoordinator
from .device_map import device_info_for_key
from .helpers import signal_keys_changed


def is_present(data: Mapping[str, Any], key: str) -> bool:
    """Return True when the payload carries a value for the key."""
    return data.get(key) not in (None, "")


class PwsWslinkEntity(CoordinatorEntity[PwsWslinkCoordinator]):
    """Entity bound to one key of the payloads of a weather station.

    Subclasses copy the payload into entity attributes in _apply_data(), which
    runs when the entity is created and on every coordinator update.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PwsWslinkCoordinator,
        description: EntityDescription,
        *,
        unique_id_suffix: str = "",
    ) -> None:
        """Initialize the entity and attach it to the device of its module."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}{unique_id_suffix}"
        self._attr_device_info = device_info_for_key(
            entry, description.key, entry.runtime_data.hub_device_id
        )
        # Entities created after a discovery expose the current payload at once.
        if (data := coordinator.data) is not None:
            self._apply_data(data)

    def _is_source_present(self, data: Mapping[str, Any]) -> bool:
        """Return True when the payload provides the value of this entity."""
        return is_present(data, self.entity_description.key)

    def _apply_data(self, data: Mapping[str, Any]) -> None:
        """Copy the payload into entity attributes."""

    @property
    @override
    def available(self) -> bool:
        """Return True before the first payload, then follow the payload content."""
        return super().available and (
            (data := self.coordinator.data) is None or self._is_source_present(data)
        )

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        """Apply the latest payload and publish the state.

        A station silent since the setup makes the coordinator fail before any
        payload, leaving no data to apply.
        """
        if (data := self.coordinator.data) is not None:
            self._apply_data(data)
        super()._handle_coordinator_update()


@callback
def async_track_entities(
    hass: HomeAssistant,
    entry: PwsWslinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    entities_for_keys: Callable[[], Iterable[Entity]],
) -> None:
    """Add the entities of the active sensor keys now and whenever they change.

    The unique ids of entities no longer built are forgotten, so a module
    removed from its device page gets its entities back as soon as the station
    reports it again.
    """
    tracked: set[str | None] = set()

    @callback
    def _async_sync_entities() -> None:
        """Add the entities of newly active keys and forget the removed ones."""
        entities = list(entities_for_keys())
        tracked.intersection_update(
            current := {entity.unique_id for entity in entities}
        )
        # The list is built before the tracked ids are updated, since the
        # platform consumes the entities after this callback returns.
        async_add_entities(
            [entity for entity in entities if entity.unique_id not in tracked]
        )
        tracked.update(current)

    entry.async_on_unload(
        async_dispatcher_connect(hass, signal_keys_changed(entry), _async_sync_entities)
    )
    _async_sync_entities()

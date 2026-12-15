"""Binary sensor platform of the Weather Station integration.

WSLink modules report their battery as a normal/low flag and the water leak
modules their leak state, both exposed as binary sensors. PWS payloads carry
neither, so the platform creates no entity for PWS stations.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import partial
from typing import Any, Final, override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import BATTERY, BATTERY_LIST, WATER_LEAK, WATER_LEAK_LIST, ApiMode
from .coordinator import PwsWslinkConfigEntry, PwsWslinkCoordinator
from .entity import PwsWslinkEntity, async_track_entities
from .helpers import loaded_sensors, to_int

# Entities only publish payloads pushed by the station and never poll.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class PwsWslinkBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe the battery and water leak binary sensor entities."""

    value_fn: Callable[[Any], bool | None]


# Station battery flag -> low battery state: 1 is normal, 0 is low or drained.
_BATTERY_LOW_BY_FLAG: Final[dict[int | None, bool]] = {0: True, 1: False}

# Station leak flag -> moisture state: 1 is a leak, 0 is dry.
_LEAK_BY_FLAG: Final[dict[int | None, bool]] = {0: False, 1: True}


def _battery_is_low(value: Any) -> bool | None:
    """Return True when the battery flag reports a low battery."""
    return _BATTERY_LOW_BY_FLAG.get(to_int(value))


def _water_leak_detected(value: Any) -> bool | None:
    """Return True when the leak flag reports moisture."""
    return _LEAK_BY_FLAG.get(to_int(value))


# Battery flags of the WSLink modules, reported in the diagnostic category.
BATTERY_BINARY_SENSORS: Final[tuple[PwsWslinkBinarySensorEntityDescription, ...]] = (
    tuple(
        PwsWslinkBinarySensorEntityDescription(
            key=battery_key,
            translation_key=BATTERY,
            device_class=BinarySensorDeviceClass.BATTERY,
            entity_category=EntityCategory.DIAGNOSTIC,
            value_fn=_battery_is_low,
        )
        for battery_key in BATTERY_LIST
    )
)

# Leak states of the Type6 water leak channels.
WATER_LEAK_BINARY_SENSORS: Final[tuple[PwsWslinkBinarySensorEntityDescription, ...]] = (
    tuple(
        PwsWslinkBinarySensorEntityDescription(
            key=leak_key,
            translation_key=WATER_LEAK,
            device_class=BinarySensorDeviceClass.MOISTURE,
            value_fn=_water_leak_detected,
        )
        for leak_key in WATER_LEAK_LIST
    )
)


class PwsWslinkBinarySensor(PwsWslinkEntity, BinarySensorEntity):
    """Battery or water leak state reported by one WSLink module."""

    entity_description: PwsWslinkBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: PwsWslinkCoordinator,
        description: PwsWslinkBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor, distinct from the sensor of the same key."""
        super().__init__(coordinator, description, unique_id_suffix="_binary")

    @override
    def _apply_data(self, data: Mapping[str, Any]) -> None:
        """Convert the payload value to the binary sensor state."""
        self._attr_is_on = self.entity_description.value_fn(
            data.get(self.entity_description.key)
        )


def _binary_sensor_entities(
    entry: PwsWslinkConfigEntry,
) -> Iterable[PwsWslinkBinarySensor]:
    """Build every binary sensor matching the currently active keys."""
    coordinator = entry.runtime_data.coordinator
    loaded = set(loaded_sensors(entry))
    return (
        PwsWslinkBinarySensor(coordinator, description)
        for description in (*BATTERY_BINARY_SENSORS, *WATER_LEAK_BINARY_SENSORS)
        if description.key in loaded
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PwsWslinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors of one WSLink station and follow key changes."""
    if entry.runtime_data.coordinator.api_mode is ApiMode.WSLINK:
        async_track_entities(
            hass, entry, async_add_entities, partial(_binary_sensor_entities, entry)
        )

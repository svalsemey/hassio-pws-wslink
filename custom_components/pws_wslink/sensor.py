"""Sensor platform of the Weather Station integration.

Most sensors expose one key of the payload as is. A few are derived locally
from other keys, which the station never pushes: the wind bearing for both
protocols, and the heat index and wind chill for PWS stations, whose WSLink
counterparts are pushed by the station itself. A derived sensor is created
once every key it is computed from is active, and is available while they are
all present in the payload.

Channel modules also get a static diagnostic sensor holding their channel
number, and the lightning strike time and distance restore their last value,
since the station only reports them relative to the latest strike.
"""

from collections.abc import Callable, Iterable, Mapping
from functools import partial
from operator import itemgetter, methodcaller
from typing import Any, Final, override

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from .const import (
    BATTERY_LIST,
    CHILL_INDEX,
    HEAT_INDEX,
    LIGHTNING_DISTANCE,
    LIGHTNING_STABILIZED_KEYS,
    OUTSIDE_HUMIDITY,
    OUTSIDE_TEMP,
    WIND_AZIMUTH,
    WIND_DIR,
    WIND_SPEED,
    ApiMode,
)
from .coordinator import PwsWslinkConfigEntry, PwsWslinkCoordinator
from .device_map import channel_of_module, device_info_for_module, module_for_key
from .entity import PwsWslinkEntity, async_track_entities, is_present
from .helpers import chill_index, heat_index, loaded_sensors, to_int
from .sensors_common import PwsWslinkSensorEntityDescription
from .sensors_pws import SENSOR_TYPES_PWS
from .sensors_wslink import SENSOR_TYPES_WSLINK

# Entities only publish payloads pushed by the station and never poll.
PARALLEL_UPDATES = 0

# Payload keys a derived sensor is computed from, and how it is computed.
type _Derivation = tuple[tuple[str, ...], Callable[[Mapping[str, Any]], Any]]

# Sensors derived locally by both protocols: the bearing of the wind direction.
_COMMON_DERIVATIONS: Final[dict[str, _Derivation]] = {
    WIND_AZIMUTH: ((WIND_DIR,), methodcaller("get", WIND_DIR)),
}

# Sensors derived locally from other keys, per protocol. WSLink stations push
# their own heat index and wind chill, computed from more accurate inputs.
_DERIVATIONS: Final[dict[ApiMode, dict[str, _Derivation]]] = {
    ApiMode.WSLINK: _COMMON_DERIVATIONS,
    ApiMode.PWS: {
        **_COMMON_DERIVATIONS,
        HEAT_INDEX: ((OUTSIDE_TEMP, OUTSIDE_HUMIDITY), heat_index),
        CHILL_INDEX: ((OUTSIDE_TEMP, WIND_SPEED), chill_index),
    },
}

# Sensor descriptions per protocol.
_SENSOR_TYPES: Final[dict[ApiMode, tuple[PwsWslinkSensorEntityDescription, ...]]] = {
    ApiMode.PWS: SENSOR_TYPES_PWS,
    ApiMode.WSLINK: SENSOR_TYPES_WSLINK,
}


class PwsWslinkSensor(PwsWslinkEntity, SensorEntity):
    """Sensor exposing one payload key, or a value derived from several keys."""

    entity_description: PwsWslinkSensorEntityDescription

    def __init__(
        self,
        coordinator: PwsWslinkCoordinator,
        description: PwsWslinkSensorEntityDescription,
        derivation: _Derivation | None,
    ) -> None:
        """Initialize the sensor from the keys its value is read from."""
        self._source_keys: tuple[str, ...]
        self._read_value: Callable[[Mapping[str, Any]], Any]
        self._source_keys, self._read_value = derivation or (
            (description.key,),
            methodcaller("get", description.key),
        )
        super().__init__(coordinator, description)

    @override
    def _is_source_present(self, data: Mapping[str, Any]) -> bool:
        """Return True when every key the value is read from is present."""
        return all(is_present(data, key) for key in self._source_keys)

    @override
    def _apply_data(self, data: Mapping[str, Any]) -> None:
        """Convert the payload value to the sensor state."""
        self._attr_native_value = self.entity_description.value_fn(
            None if (value := self._read_value(data)) == "" else value
        )


class PwsWslinkLightningSensor(PwsWslinkSensor, RestoreEntity):
    """Lightning strike time or distance, seeding the station tracker on restore.

    The coordinator publishes these keys even before a coherent strike is
    known, so availability follows the presence of the key, not of its value.
    """

    @override
    def _is_source_present(self, data: Mapping[str, Any]) -> bool:
        """Return True when the payload carries the key, even without a value."""
        return self.entity_description.key in data

    @override
    async def async_added_to_hass(self) -> None:
        """Seed the shared lightning tracker with the restored value."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is None:
            return
        if self.entity_description.key == LIGHTNING_DISTANCE:
            self.coordinator.lightning.distance = to_int(last_state.state)
        elif (restored := dt_util.parse_datetime(last_state.state)) is not None:
            self.coordinator.lightning.last_strike = dt_util.as_utc(restored)


class PwsWslinkChannelSensor(SensorEntity):
    """Static diagnostic sensor exposing the channel number of a channel module."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "channel_number"
    _attr_icon = "mdi:numeric"

    def __init__(self, entry: PwsWslinkConfigEntry, module: str, channel: int) -> None:
        """Initialize the channel number sensor of one module."""
        self._attr_unique_id = f"{entry.entry_id}_{module}_channel_number"
        self._attr_device_info = device_info_for_module(
            entry, module, entry.runtime_data.hub_device_id
        )
        self._attr_native_value = channel


def _sensor_entities(entry: PwsWslinkConfigEntry) -> Iterable[SensorEntity]:
    """Build every sensor entity matching the currently active keys."""
    coordinator = entry.runtime_data.coordinator
    api_mode = coordinator.api_mode
    derivations = _DERIVATIONS[api_mode]
    loaded = loaded_sensors(entry)
    requested = set(loaded)
    # Derived sensors are requested once every key they are computed from is.
    requested |= {
        key
        for key, (source_keys, _) in derivations.items()
        if requested.issuperset(source_keys)
    }
    # WSLink batteries reporting a state are exposed as binary sensors instead.
    excluded = BATTERY_LIST if api_mode is ApiMode.WSLINK else ()

    yield from (
        (
            PwsWslinkLightningSensor
            if description.key in LIGHTNING_STABILIZED_KEYS
            else PwsWslinkSensor
        )(coordinator, description, derivations.get(description.key))
        for description in _SENSOR_TYPES[api_mode]
        if description.key in requested and description.key not in excluded
    )
    channels = {
        module: channel
        for module in map(module_for_key, loaded)
        if (channel := channel_of_module(module)) is not None
    }
    yield from (
        PwsWslinkChannelSensor(entry, module, channel)
        for module, channel in sorted(channels.items(), key=itemgetter(1))
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PwsWslinkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of one station and follow later key changes."""
    async_track_entities(
        hass, entry, async_add_entities, partial(_sensor_entities, entry)
    )

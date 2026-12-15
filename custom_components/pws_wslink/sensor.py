"""Sensor platform of the Weather Station integration.

Most sensors expose one key of the payload, converted to a number. A few are
derived locally from other keys, which the station never pushes: the wind
bearing for both protocols, and the heat index and wind chill for PWS
stations, whose WSLink counterparts are pushed by the station itself. A
derived sensor is created once every key it is computed from is active, and
is available while they are all present in the payload.

Both protocols report the same core measurements, in imperial units for PWS
and in metric units for WSLink, so their descriptions are built once from the
units of each protocol; WSLink stations add the measurements of their extra
modules.

Channel modules also get a static diagnostic sensor holding their channel
number, and the lightning strike time and distance restore their last value,
since the station only reports them relative to the latest strike.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from operator import itemgetter, methodcaller
from typing import Any, Final, override

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    UV_INDEX,
    EntityCategory,
    UnitOfDensity,
    UnitOfIrradiance,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfRatio,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfVolumetricFlux,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import (
    BARO_PRESSURE,
    BATTERY,
    CHILL_INDEX,
    CO,
    CO2,
    DEW_POINT,
    FEELS_LIKE,
    HCHO,
    HEAT_INDEX,
    HUMIDITY,
    INDOOR_HUMIDITY,
    INDOOR_TEMP,
    LIGHTNING_COUNT_KEYS,
    LIGHTNING_DISTANCE,
    LIGHTNING_STABILIZED_KEYS,
    LIGHTNING_STRIKE_TIME,
    OUTSIDE_HUMIDITY,
    OUTSIDE_TEMP,
    PM10,
    PM10_AQI,
    PM25,
    PM25_AQI,
    RAIN_RATE,
    RAINFALL_DAILY,
    RAINFALL_HOURLY,
    RAINFALL_MONTHLY,
    RAINFALL_WEEKLY,
    RAINFALL_YEARLY,
    SOLAR_RADIATION,
    T8_BATTERY,
    T9_BATTERY,
    T10_BATTERY,
    T11_BATTERY,
    T234_HUMIDITY_KEYS,
    T234_TEMP_KEYS,
    TEMPERATURE,
    UV,
    VOC,
    WBGT_TEMP,
    WIND_AZIMUTH,
    WIND_DIR,
    WIND_GUST,
    WIND_SPEED,
    ApiMode,
    UnitOfDir,
    VOCLevel,
)
from .coordinator import PwsWslinkConfigEntry, PwsWslinkCoordinator
from .device_map import channel_of_module, device_info_for_module, module_for_key
from .entity import PwsWslinkEntity, async_track_entities, is_present
from .helpers import (
    battery_5step_to_pct,
    chill_index,
    heat_index,
    loaded_sensors,
    to_int,
    to_number,
    voc_level_to_text,
    wind_dir_to_text,
)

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


@dataclass(frozen=True, kw_only=True)
class PwsWslinkSensorEntityDescription(SensorEntityDescription):
    """Describe a sensor reading one payload key.

    Most payload values are measurements reported as decimal numbers, hence
    the defaults of the state class and of the conversion.
    """

    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    value_fn: Callable[[Any], StateType | datetime] = to_number


@dataclass(frozen=True, slots=True, kw_only=True)
class _StationUnits:
    """Units a protocol reports its measurements in."""

    temperature: UnitOfTemperature
    pressure: UnitOfPressure
    speed: UnitOfSpeed
    rain_rate: UnitOfVolumetricFlux
    rain_depth: UnitOfPrecipitationDepth


# PWS stations follow the imperial units of the Weather Underground protocol.
_PWS_UNITS: Final = _StationUnits(
    temperature=UnitOfTemperature.FAHRENHEIT,
    pressure=UnitOfPressure.INHG,
    speed=UnitOfSpeed.MILES_PER_HOUR,
    rain_rate=UnitOfVolumetricFlux.INCHES_PER_HOUR,
    rain_depth=UnitOfPrecipitationDepth.INCHES,
)

# WSLink stations report metric units.
_WSLINK_UNITS: Final = _StationUnits(
    temperature=UnitOfTemperature.CELSIUS,
    pressure=UnitOfPressure.HPA,
    speed=UnitOfSpeed.METERS_PER_SECOND,
    rain_rate=UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR,
    rain_depth=UnitOfPrecipitationDepth.MILLIMETERS,
)


def _temperature(
    key: str,
    unit: UnitOfTemperature,
    *,
    translation_key: str | None = None,
    precision: int | None = None,
) -> PwsWslinkSensorEntityDescription:
    """Describe a temperature, named after its key unless told otherwise."""
    return PwsWslinkSensorEntityDescription(
        key=key,
        translation_key=translation_key or key,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=unit,
        suggested_display_precision=precision,
    )


def _rainfall(
    key: str, unit: UnitOfPrecipitationDepth
) -> PwsWslinkSensorEntityDescription:
    """Describe a rainfall total over a period."""
    return PwsWslinkSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.PRECIPITATION,
        native_unit_of_measurement=unit,
        suggested_display_precision=2,
    )


def _station_descriptions(
    units: _StationUnits,
) -> tuple[PwsWslinkSensorEntityDescription, ...]:
    """Describe the measurements both protocols report, in the given units."""
    return (
        *(
            _temperature(key, units.temperature, translation_key=TEMPERATURE)
            for key in (INDOOR_TEMP, OUTSIDE_TEMP, *T234_TEMP_KEYS)
        ),
        *(
            PwsWslinkSensorEntityDescription(
                key=key,
                translation_key=HUMIDITY,
                device_class=SensorDeviceClass.HUMIDITY,
                native_unit_of_measurement=PERCENTAGE,
            )
            for key in (INDOOR_HUMIDITY, OUTSIDE_HUMIDITY, *T234_HUMIDITY_KEYS)
        ),
        _temperature(DEW_POINT, units.temperature),
        *(
            _temperature(key, units.temperature, precision=1)
            for key in (HEAT_INDEX, CHILL_INDEX)
        ),
        PwsWslinkSensorEntityDescription(
            key=BARO_PRESSURE,
            translation_key=BARO_PRESSURE,
            device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
            native_unit_of_measurement=units.pressure,
        ),
        *(
            PwsWslinkSensorEntityDescription(
                key=key,
                translation_key=key,
                device_class=SensorDeviceClass.WIND_SPEED,
                native_unit_of_measurement=units.speed,
            )
            for key in (WIND_SPEED, WIND_GUST)
        ),
        PwsWslinkSensorEntityDescription(
            key=WIND_DIR,
            translation_key=WIND_DIR,
            device_class=SensorDeviceClass.WIND_DIRECTION,
            state_class=SensorStateClass.MEASUREMENT_ANGLE,
            native_unit_of_measurement=DEGREE,
            value_fn=to_int,
        ),
        PwsWslinkSensorEntityDescription(
            key=WIND_AZIMUTH,
            translation_key=WIND_AZIMUTH,
            device_class=SensorDeviceClass.ENUM,
            state_class=None,
            options=list(UnitOfDir),
            value_fn=wind_dir_to_text,
        ),
        PwsWslinkSensorEntityDescription(
            key=RAIN_RATE,
            translation_key=RAIN_RATE,
            device_class=SensorDeviceClass.PRECIPITATION_INTENSITY,
            native_unit_of_measurement=units.rain_rate,
            suggested_display_precision=2,
        ),
        _rainfall(RAINFALL_DAILY, units.rain_depth),
        PwsWslinkSensorEntityDescription(
            key=SOLAR_RADIATION,
            translation_key=SOLAR_RADIATION,
            device_class=SensorDeviceClass.IRRADIANCE,
            native_unit_of_measurement=UnitOfIrradiance.WATTS_PER_SQUARE_METER,
        ),
        PwsWslinkSensorEntityDescription(
            key=UV, translation_key=UV, native_unit_of_measurement=UV_INDEX
        ),
    )


# Measurements only WSLink stations report, through their extra modules.
_WSLINK_ONLY_DESCRIPTIONS: Final[tuple[PwsWslinkSensorEntityDescription, ...]] = (
    *(
        _rainfall(key, _WSLINK_UNITS.rain_depth)
        for key in (RAINFALL_HOURLY, RAINFALL_WEEKLY, RAINFALL_MONTHLY, RAINFALL_YEARLY)
    ),
    *(
        _temperature(key, _WSLINK_UNITS.temperature, precision=1)
        for key in (FEELS_LIKE, WBGT_TEMP)
    ),
    PwsWslinkSensorEntityDescription(
        key=LIGHTNING_STRIKE_TIME,
        translation_key=LIGHTNING_STRIKE_TIME,
        device_class=SensorDeviceClass.TIMESTAMP,
        state_class=None,
        value_fn=dt_util.as_utc,
    ),
    PwsWslinkSensorEntityDescription(
        key=LIGHTNING_DISTANCE,
        translation_key=LIGHTNING_DISTANCE,
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        value_fn=to_int,
    ),
    *(
        PwsWslinkSensorEntityDescription(key=key, translation_key=key, value_fn=to_int)
        for key in LIGHTNING_COUNT_KEYS
    ),
    *(
        PwsWslinkSensorEntityDescription(
            key=key,
            translation_key=key,
            device_class=device_class,
            native_unit_of_measurement=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
            value_fn=to_int,
        )
        for key, device_class in (
            (PM25, SensorDeviceClass.PM25),
            (PM10, SensorDeviceClass.PM10),
        )
    ),
    *(
        PwsWslinkSensorEntityDescription(
            key=key,
            translation_key=key,
            device_class=SensorDeviceClass.AQI,
            value_fn=to_int,
        )
        for key in (PM25_AQI, PM10_AQI)
    ),
    PwsWslinkSensorEntityDescription(
        key=HCHO,
        translation_key=HCHO,
        device_class=SensorDeviceClass.VOLATILE_ORGANIC_COMPOUNDS_PARTS,
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_BILLION,
        value_fn=to_int,
    ),
    PwsWslinkSensorEntityDescription(
        key=VOC,
        translation_key=VOC,
        device_class=SensorDeviceClass.ENUM,
        state_class=None,
        options=list(VOCLevel),
        value_fn=voc_level_to_text,
    ),
    *(
        PwsWslinkSensorEntityDescription(
            key=key,
            translation_key=key,
            device_class=device_class,
            native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
            value_fn=to_int,
        )
        for key, device_class in (
            (CO2, SensorDeviceClass.CO2),
            (CO, SensorDeviceClass.CO),
        )
    ),
    # Air quality modules report their battery in 0-5 steps, the others with a
    # normal/low flag exposed by binary sensors.
    *(
        PwsWslinkSensorEntityDescription(
            key=key,
            translation_key=BATTERY,
            entity_category=EntityCategory.DIAGNOSTIC,
            device_class=SensorDeviceClass.BATTERY,
            native_unit_of_measurement=PERCENTAGE,
            suggested_display_precision=0,
            value_fn=battery_5step_to_pct,
        )
        for key in (T8_BATTERY, T9_BATTERY, T10_BATTERY, T11_BATTERY)
    ),
)

# Sensor descriptions per protocol.
_SENSOR_TYPES: Final[dict[ApiMode, tuple[PwsWslinkSensorEntityDescription, ...]]] = {
    ApiMode.PWS: _station_descriptions(_PWS_UNITS),
    ApiMode.WSLINK: (
        *_station_descriptions(_WSLINK_UNITS),
        *_WSLINK_ONLY_DESCRIPTIONS,
    ),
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
        self._attr_native_value = (
            None
            if (value := self._read_value(data)) in (None, "")
            else self.entity_description.value_fn(value)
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
    # The channel never changes, so the sensor is only useful on demand.
    _attr_entity_registry_enabled_default = False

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

    yield from (
        (
            PwsWslinkLightningSensor
            if description.key in LIGHTNING_STABILIZED_KEYS
            else PwsWslinkSensor
        )(coordinator, description, derivations.get(description.key))
        for description in _SENSOR_TYPES[api_mode]
        if description.key in requested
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

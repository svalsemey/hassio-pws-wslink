"""Utils for Weather Station."""

from collections.abc import Mapping
from contextlib import suppress
from datetime import datetime, timedelta
import math
import re
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .const import (
    AZIMUTH,
    CONNECTION_GATED_SENSORS,
    CONNECTION_KEYS,
    CREDENTIAL_FIELDS,
    DOMAIN,
    INVALID_CREDENTIALS,
    OUTSIDE_HUMIDITY,
    OUTSIDE_TEMP,
    REMAP_ITEMS_PWS,
    REMAP_ITEMS_WSLINK,
    SENSORS_TO_LOAD,
    VOC_LEVEL_MAP,
    WIND_SPEED,
    UnitOfDir,
    VOCLevel,
)

_CREDENTIAL_SEPARATORS = re.compile(r"[\s_-]+")


async def translations(
    hass: HomeAssistant,
    translation_domain: str,
    translation_key: str,
    category: str,
    *,
    key: str = "message",
) -> str:
    """Return one translated string, or an empty string when it is missing.

    `category` is the top-level section of the translation files holding the key,
    for instance "entity" or "exceptions".
    """
    return (
        await async_get_translations(
            hass, hass.config.language, category, [translation_domain]
        )
    ).get(f"component.{translation_domain}.{category}.{translation_key}.{key}", "")


async def translated_notification(
    hass: HomeAssistant,
    translation_key: str,
    translation_placeholders: dict[str, str],
    notification_id: str,
) -> None:
    """Create a persistent notification translated in the language of the user.

    A translation file has no section for notifications, so the message and its
    title are stored in the exceptions section, under the translation key and
    the same key suffixed with "_title".
    """
    message, title = [
        await translations(hass, DOMAIN, key, "exceptions")
        for key in (translation_key, f"{translation_key}_title")
    ]
    persistent_notification.async_create(
        hass, message.format(**translation_placeholders), title, notification_id
    )


def anonymize(data: Mapping[str, Any]) -> dict[str, Any]:
    """Return the received payload without the station credentials."""
    return {key: value for key, value in data.items() if key not in CREDENTIAL_FIELDS}


def is_placeholder_credential(value: str) -> bool:
    """Return True when a credential is blank or a well-known placeholder label.

    Matching ignores case, surrounding blanks and the separator used between
    words, so "Station ID", "station-id" and " _STATION_ID_ " are all rejected.
    """
    normalized = _CREDENTIAL_SEPARATORS.sub("_", value.strip().upper()).strip("_")
    return not normalized or normalized in INVALID_CREDENTIALS


def signal_keys_changed(config_entry: ConfigEntry) -> str:
    """Return the dispatcher signal announcing a change in the active sensor keys."""
    return f"{DOMAIN}_keys_changed_{config_entry.entry_id}"


def ha_https_enabled(hass: HomeAssistant) -> bool:
    """Best-effort detection of HTTPS availability for HA."""
    internal = (hass.config.internal_url or "").lower()
    external = (hass.config.external_url or "").lower()

    if internal.startswith("https://") or external.startswith("https://"):
        return True

    return bool(getattr(hass.http, "ssl_certificate", None))


def to_number(value: Any) -> int | float | None:
    """Convert a payload value to a number, None when it is not a finite one.

    Values sent without decimals stay integers, so their state keeps the format
    the station sent. Placeholders some stations send for a missing reading,
    such as "--", give None instead of a state Home Assistant would refuse.
    """
    if isinstance(value, str):
        with suppress(ValueError):
            return int(value)
    with suppress(TypeError, ValueError):
        if math.isfinite(number := float(value)):
            return number
    return None


def to_int(value: Any) -> int | None:
    """Convert a payload value to an integer, None when it is not a finite number."""
    return None if (number := to_number(value)) is None else int(number)


def minutes_since_to_timestamp(value: str | float | None) -> datetime | None:
    """Convert minutes since the last strike to a UTC timestamp.

    The station reports whole minutes, so the result is rounded down to the
    minute as well.
    """
    minutes = to_int(value)
    if minutes is None or minutes < 0:
        return None

    return (dt_util.utcnow() - timedelta(minutes=minutes)).replace(
        second=0, microsecond=0
    )


def remap_items_pws(entities: Mapping[str, Any]) -> dict[str, Any]:
    """Remap items in query."""
    items = {}
    for item in entities:
        if item in REMAP_ITEMS_PWS:
            items[REMAP_ITEMS_PWS[item]] = entities[item]

    return items


def _is_connected_flag(value: Any) -> bool | None:
    """Return True/False when parsable, None when unknown."""
    flag = to_int(value)
    return None if flag is None else flag == 1


def remap_items_wslink(entities: Mapping[str, Any]) -> dict[str, Any]:
    """Remap items in query for WSLink API."""
    items = {}
    for item in entities:
        if item in REMAP_ITEMS_WSLINK:
            items[REMAP_ITEMS_WSLINK[item]] = entities[item]

    for conn_key, gated in CONNECTION_GATED_SENSORS.items():
        # connection keys are remapped in `items`
        connected = _is_connected_flag(items.get(conn_key))

        # Uniform behavior for all WSLink modules:
        # if cn is missing / empty / 0 -> remove all gated sensors
        if connected is True:
            continue

        for sensor_key in gated:
            items.pop(sensor_key, None)

    # Connection markers are internal-only: never expose them as discoverable sensors.
    for conn_key in CONNECTION_KEYS:
        items.pop(conn_key, None)

    return items


def loaded_sensors(config_entry: ConfigEntry) -> list[str]:
    """Return the sensor keys already loaded for this config entry."""
    return config_entry.data.get(SENSORS_TO_LOAD) or []


def wind_dir_to_text(degrees: Any) -> UnitOfDir | None:
    """Return the compass point of a wind direction given in degrees.

    Each of the 16 points spans 22.5° centered on its direction, so north
    spans from 348.75° to 11.25°.
    """
    return (
        None
        if (value := to_number(degrees)) is None
        else AZIMUTH[int((value - 11.25) % 360 / 22.5)]
    )


def heat_index(data: Mapping[str, Any]) -> float | None:
    """Return the NWS heat index of the outdoor temperature and humidity.

    Values are in Fahrenheit, as sent by PWS stations. The simple formula is
    used while its average with the temperature stays below 80 °F, then the
    Rothfusz regression with its adjustments for very dry and very humid air,
    as described on https://www.wpc.ncep.noaa.gov/html/heatindex_equation.shtml.
    """
    if (temp := to_number(data.get(OUTSIDE_TEMP))) is None or (
        rh := to_number(data.get(OUTSIDE_HUMIDITY))
    ) is None:
        return None

    if ((simple := 0.5 * (temp + 61 + (temp - 68) * 1.2 + rh * 0.094)) + temp) / 2 < 80:
        return round(simple, 2)

    index = (
        -42.379
        + 2.04901523 * temp
        + 10.14333127 * rh
        - 0.22475541 * temp * rh
        - 0.00683783 * temp * temp
        - 0.05481717 * rh * rh
        + 0.00122874 * temp * temp * rh
        + 0.00085282 * temp * rh * rh
        - 0.00000199 * temp * temp * rh * rh
    )
    if rh < 13 and 80 <= temp <= 112:
        index -= (13 - rh) / 4 * math.sqrt((17 - abs(temp - 95)) / 17)
    elif rh > 85 and 80 <= temp <= 87:
        index += (rh - 85) / 10 * (87 - temp) / 5
    return round(index, 2)


def chill_index(data: Mapping[str, Any]) -> float | None:
    """Return the NWS wind chill of the outdoor temperature and wind speed.

    Values are in Fahrenheit and miles per hour, as sent by PWS stations. The
    formula is only defined below 50 °F with a wind above 3 mph, the
    temperature itself is returned otherwise.
    """
    if (temp := to_number(data.get(OUTSIDE_TEMP))) is None or (
        wind := to_number(data.get(WIND_SPEED))
    ) is None:
        return None

    if temp >= 50 or wind <= 3:
        return temp
    return round(
        35.74 + 0.6215 * temp + (0.4275 * temp - 35.75) * math.pow(wind, 0.16), 2
    )


def voc_level_to_text(value: Any) -> VOCLevel | None:
    """Map the 1-5 VOC level to its text state."""
    level = to_int(value)
    return None if level is None else VOC_LEVEL_MAP.get(level)


def battery_5step_to_pct(value: Any) -> int | None:
    """Convert the 0-5 battery steps to a percentage."""
    steps = to_int(value)
    return None if steps is None else round(steps / 5 * 100)

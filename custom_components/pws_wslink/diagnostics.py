"""Diagnostics of the Weather Station integration.

Config entry diagnostics hold the redacted entry, whose data lists the sensor
keys discovered so far, the protocol and the endpoint the station pushes to,
and the state of the coordinator with the time of the last payload and the
silence tolerated before the entities become unavailable. They also hold that
payload as received, without the station credentials, along with the keys the
integration does not map to any sensor, which reveal the fields of modules not
supported yet, and the state of the lightning tracker the strike time and
distance depend on.

The rejected requests reveal why a station does not get through: those carrying
the station id, rejected for a wrong password or protocol, and those carrying
no known station id or no credentials at all, which no entry can be sure to
own and which every entry therefore reports.
"""

from dataclasses import asdict
from typing import Any, Final

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import (
    API_MODE_BY_URI,
    REMAP_ITEMS_PWS,
    REMAP_ITEMS_WSLINK,
    STATION_ID,
    STATION_PASSWORD,
    ApiMode,
)
from .coordinator import PwsWslinkConfigEntry
from .routes import DATA_ROUTER

# The station id is also the title and the unique id of the entry.
TO_REDACT: Final = frozenset({STATION_ID, STATION_PASSWORD, "title", "unique_id"})

# Payload fields mapped to a sensor key, per protocol.
_MAPPED_FIELDS: Final = {
    ApiMode.PWS: REMAP_ITEMS_PWS,
    ApiMode.WSLINK: REMAP_ITEMS_WSLINK,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PwsWslinkConfigEntry
) -> dict[str, Any]:
    """Return the diagnostics of one weather station."""
    coordinator = entry.runtime_data.coordinator
    payload = coordinator.last_payload or {}
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "endpoint": next(
            uri
            for uri, api_mode in API_MODE_BY_URI.items()
            if api_mode is coordinator.api_mode
        ),
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "last_exception": coordinator.last_exception
            and repr(coordinator.last_exception),
            "last_payload_time": coordinator.last_payload_time,
            "silence_delay": coordinator.silence_delay.total_seconds(),
            "data": coordinator.data,
        },
        "last_payload": coordinator.last_payload,
        "unmapped_fields": sorted(
            payload.keys() - _MAPPED_FIELDS[coordinator.api_mode]
        ),
        "lightning": {
            "last_strike": coordinator.lightning.last_strike,
            "distance": coordinator.lightning.distance,
        },
        "rejected_requests": {
            "station": asdict(coordinator.rejected),
            "unknown_station": asdict(hass.data[DATA_ROUTER].unattributed),
        },
    }

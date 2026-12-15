"""Config flow of the Weather Station integration.

One config entry is created per station, identified by its station id, which
is also the title of the entry. The credentials and the protocol are stored in
the entry data, and the reconfigure step changes them, reloading the entry so
the station is served with its new settings.

Recent stations often push their payloads over HTTPS only, so adding a station
asks for a confirmation when Home Assistant does not look reachable over HTTPS.
The integration has no options: the developer log of earlier versions is
replaced by the debug logging Home Assistant offers for every integration.
"""

from typing import Any, Final, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    API_MODE,
    DOMAIN,
    STATION_ID,
    STATION_PASSWORD,
    URL_WSLINK_ADDON,
    ApiMode,
)
from .helpers import ha_https_enabled, is_placeholder_credential

# Checkbox confirming that the station can reach Home Assistant without HTTPS.
CONFIRM_HTTPS: Final = "confirm_https"

# Credentials and protocol of one station, prefilled with suggested values.
_CREDENTIALS_SCHEMA: Final = probatio.Schema(
    {
        probatio.Required(STATION_ID): str,
        probatio.Required(STATION_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        probatio.Required(API_MODE, default=ApiMode.PWS): SelectSelector(
            SelectSelectorConfig(
                options=list(ApiMode),
                mode=SelectSelectorMode.DROPDOWN,
                translation_key=API_MODE,
            )
        ),
    }
)

# Confirmation asked when Home Assistant is not reachable over HTTPS.
_CONFIRM_HTTPS_SCHEMA: Final = probatio.Schema(
    {probatio.Required(CONFIRM_HTTPS, default=False): bool}
)


def _trimmed(user_input: dict[str, Any]) -> dict[str, Any]:
    """Return the input with surrounding blanks removed from the credentials."""
    return {
        **user_input,
        STATION_ID: user_input[STATION_ID].strip(),
        STATION_PASSWORD: user_input[STATION_PASSWORD].strip(),
    }


def _credential_errors(user_input: dict[str, Any]) -> dict[str, str] | None:
    """Return the credential form errors, None when both fields are valid."""
    if is_placeholder_credential(user_input[STATION_ID]):
        return {STATION_ID: "valid_station_id"}
    if is_placeholder_credential(user_input[STATION_PASSWORD]):
        return {STATION_PASSWORD: "valid_station_password"}
    if user_input[STATION_PASSWORD] == user_input[STATION_ID]:
        return {"base": "valid_credentials_match"}
    return None


class PwsWslinkConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add one weather station, or change its settings."""

    VERSION = 3

    def __init__(self) -> None:
        """Initialize the flow without validated input."""
        self._validated_input: dict[str, Any] = {}

    def _async_create(self) -> ConfigFlowResult:
        """Create the entry of the station, titled with its station id."""
        return self.async_create_entry(
            title=self._validated_input[STATION_ID], data=self._validated_input
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the credentials and the protocol of the station."""
        errors: dict[str, str] | None = None
        if user_input is not None:
            user_input = _trimmed(user_input)
            if (errors := _credential_errors(user_input)) is None:
                await self.async_set_unique_id(user_input[STATION_ID])
                self._abort_if_unique_id_configured()
                self._validated_input = user_input
                return (
                    self._async_create()
                    if ha_https_enabled(self.hass)
                    else await self.async_step_https_warning()
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _CREDENTIALS_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_https_warning(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Warn the user when Home Assistant is not reachable over HTTPS."""
        if user_input is not None and user_input[CONFIRM_HTTPS]:
            return self._async_create()
        return self.async_show_form(
            step_id="https_warning",
            data_schema=_CONFIRM_HTTPS_SCHEMA,
            errors=None if user_input is None else {"base": CONFIRM_HTTPS},
            description_placeholders={"url_wslink_addon": URL_WSLINK_ADDON},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the credentials or the protocol of the station.

        A new station id renames the entry, unless another station already
        uses it. The discovered sensors are kept, so the entities of the
        station are recreated as soon as it reports again.
        """
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] | None = None
        if user_input is not None:
            user_input = _trimmed(user_input)
            station_id = user_input[STATION_ID]
            renamed = station_id != entry.unique_id
            if (errors := _credential_errors(user_input)) is None and (
                renamed
                and self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, station_id
                )
            ):
                errors = {STATION_ID: "duplicate_station"}
            if errors is None:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=station_id,
                    title=station_id if renamed else entry.title,
                    data_updates=user_input,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                _CREDENTIALS_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )

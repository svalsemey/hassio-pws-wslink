"""Config flow of the Weather Station integration.

One config entry is created per station, identified by its station id, which
is also the title of the entry. The credentials and the protocol are stored
both in the entry data, as entered at creation, and in the entry options,
which the options flow edits and the coordinator reads.

Recent stations often push their payloads over HTTPS only, so both flows ask
for a confirmation when Home Assistant does not look reachable over HTTPS
before saving the credentials.
"""

from collections.abc import Callable
from typing import Any, Final, override

import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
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
    DEV_DBG,
    DOMAIN,
    SENSORS_TO_LOAD,
    STATION_ID,
    STATION_PASSWORD,
    URL_WSLINK_ADDON,
    ApiMode,
)
from .coordinator import PwsWslinkConfigEntry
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
        probatio.Optional(DEV_DBG, default=False): bool,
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


def _credential_errors(user_input: dict[str, Any]) -> dict[str, str]:
    """Return the credential form errors, empty when both fields are valid."""
    if is_placeholder_credential(user_input[STATION_ID]):
        return {STATION_ID: "valid_station_id"}
    if is_placeholder_credential(user_input[STATION_PASSWORD]):
        return {STATION_PASSWORD: "valid_station_password"}
    if user_input[STATION_PASSWORD] == user_input[STATION_ID]:
        return {"base": "valid_credentials_match"}
    return {}


def _https_warning_step(
    flow: ConfigFlow | OptionsFlow,
    user_input: dict[str, Any] | None,
    finish: Callable[[], ConfigFlowResult],
) -> ConfigFlowResult:
    """Show the HTTPS warning, then finish the flow once it is confirmed."""
    if user_input is not None and user_input[CONFIRM_HTTPS]:
        return finish()
    return flow.async_show_form(
        step_id="https_warning",
        data_schema=_CONFIRM_HTTPS_SCHEMA,
        errors=None if user_input is None else {"base": CONFIRM_HTTPS},
        description_placeholders={"url_wslink_addon": URL_WSLINK_ADDON},
    )


class PwsWslinkOptionsFlow(OptionsFlow):
    """Edit the credentials and the protocol of one configured station."""

    def __init__(self) -> None:
        """Initialize the flow without validated input."""
        self._validated_input: dict[str, Any] = {}

    def _async_save(self) -> ConfigFlowResult:
        """Store the options, renaming the entry when the station id changed.

        The discovered sensor keys are carried over, since the form does not
        hold them.
        """
        if (station_id := self._validated_input[STATION_ID]) != (
            self.config_entry.unique_id
        ):
            self.hass.config_entries.async_update_entry(
                self.config_entry, unique_id=station_id, title=station_id
            )
        keys = self.config_entry.options.get(SENSORS_TO_LOAD)
        return self.async_create_entry(
            data={
                **self._validated_input,
                SENSORS_TO_LOAD: keys if isinstance(keys, list) else [],
            }
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the credentials and the protocol of this station."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _trimmed(user_input)
            if not (errors := _credential_errors(user_input)) and any(
                entry.unique_id == user_input[STATION_ID]
                and entry.entry_id != self.config_entry.entry_id
                for entry in self.hass.config_entries.async_entries(DOMAIN)
            ):
                errors = {STATION_ID: "duplicate_station"}
            if not errors:
                self._validated_input = user_input
                return (
                    self._async_save()
                    if ha_https_enabled(self.hass)
                    else await self.async_step_https_warning()
                )

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _CREDENTIALS_SCHEMA,
                user_input or {**self.config_entry.data, **self.config_entry.options},
            ),
            errors=errors,
        )

    async def async_step_https_warning(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Warn the user when Home Assistant is not reachable over HTTPS."""
        return _https_warning_step(self, user_input, self._async_save)


class PwsWslinkConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add one weather station."""

    VERSION = 2

    def __init__(self) -> None:
        """Initialize the flow without validated input."""
        self._validated_input: dict[str, Any] = {}

    def _async_create(self) -> ConfigFlowResult:
        """Create the entry of the station, titled with its station id."""
        return self.async_create_entry(
            title=self._validated_input[STATION_ID],
            data=self._validated_input,
            options=self._validated_input,
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the credentials and the protocol of the station."""
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input = _trimmed(user_input)
            if not (errors := _credential_errors(user_input)):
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
        return _https_warning_step(self, user_input, self._async_create)

    @staticmethod
    @callback
    @override
    def async_get_options_flow(
        config_entry: PwsWslinkConfigEntry,
    ) -> PwsWslinkOptionsFlow:
        """Return the options flow of a station."""
        return PwsWslinkOptionsFlow()

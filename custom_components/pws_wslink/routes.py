"""HTTP views routing station payloads to the config entry they authenticate to.

Every station pushes to the same two endpoints, one per protocol. Views can not
be removed from the Home Assistant HTTP server, so they are registered once,
with a single router kept for the lifetime of Home Assistant, and each config
entry registers its coordinator to the router while it is loaded.

Rejected requests are counted with the reason of the last one, for the
diagnostics: by the station whose id they carry, or by the router when they
carry no known station id. The received credentials are never kept.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from logging import getLogger
from typing import Any, Final, Protocol

from aiohttp.web import Request, Response
from aiohttp.web_exceptions import HTTPUnauthorized

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    API_MODE_BY_URI,
    CREDENTIAL_FIELDS_BY_MODE,
    DOMAIN,
    ApiMode,
    RejectionReason,
)

_LOGGER = getLogger(__name__)


@dataclass(slots=True)
class PwsWslinkRejectedRequests:
    """Requests rejected for one station, or for no known station."""

    count: int = 0
    last_time: datetime | None = None
    last_endpoint: str | None = None
    last_reason: RejectionReason | None = None

    def record(self, endpoint: str, reason: RejectionReason) -> None:
        """Count one rejected request and remember why it was rejected."""
        self.count += 1
        self.last_time = dt_util.utcnow()
        self.last_endpoint = endpoint
        self.last_reason = reason


class PwsWslinkStationHandler(Protocol):
    """Interface a coordinator exposes to the router."""

    @property
    def api_mode(self) -> ApiMode:
        """Return the protocol the station is configured to use."""

    @property
    def rejected(self) -> PwsWslinkRejectedRequests:
        """Return the requests rejected while carrying the station id."""

    def match_credentials(
        self, station_id: str, station_password: str
    ) -> tuple[bool, bool]:
        """Return whether the station id and the password match, in constant time."""

    async def async_handle_payload(self, data: Mapping[str, Any]) -> None:
        """Process one authenticated payload."""


class PwsWslinkRouter:
    """Dispatch incoming payloads to the station they authenticate to.

    All stations share the same two endpoints, so a payload is routed by the
    credentials it carries rather than by the URL it was sent to.
    """

    def __init__(self) -> None:
        """Initialize a router without any station."""
        self._handlers: dict[str, PwsWslinkStationHandler] = {}
        self.unattributed = PwsWslinkRejectedRequests()

    def async_register_views(self, hass: HomeAssistant) -> None:
        """Register one Home Assistant view per supported endpoint."""
        for url, api_mode in API_MODE_BY_URI.items():
            hass.http.register_view(PwsWslinkView(self, url, api_mode))

    @callback
    def async_register(
        self, entry_id: str, handler: PwsWslinkStationHandler
    ) -> CALLBACK_TYPE:
        """Add or replace the handler of one config entry.

        The returned callback drops the handler again.
        """
        self._handlers[entry_id] = handler

        @callback
        def _async_unregister() -> None:
            """Drop the handler of the config entry."""
            self._handlers.pop(entry_id, None)

        return _async_unregister

    async def async_dispatch(self, api_mode: ApiMode, request: Request) -> Response:
        """Authenticate a payload and hand it over to the matching station."""
        data = dict(request.query) | dict(await request.post())
        id_field, password_field = CREDENTIAL_FIELDS_BY_MODE[api_mode]
        station_id = data.get(id_field)
        station_password = data.get(password_field)
        # Form uploads are never credentials, only plain text values are.
        if not (isinstance(station_id, str) and isinstance(station_password, str)):
            raise self._rejection(
                self.unattributed,
                api_mode,
                request.path,
                RejectionReason.MISSING_CREDENTIALS,
            )

        # Every station is compared so the response time does not reveal which
        # station matched, nor how many are configured.
        matches = [
            (handler, *handler.match_credentials(station_id, station_password))
            for handler in list(self._handlers.values())
        ]
        if (
            matched := next(
                (
                    handler
                    for handler, id_matches, password_matches in matches
                    if id_matches and password_matches and handler.api_mode is api_mode
                ),
                None,
            )
        ) is not None:
            await matched.async_handle_payload(data)
            return Response(body="OK", status=HTTPStatus.OK)

        # The reason is only worked out once the request is rejected, from
        # comparisons already made for every station.
        owner, password_matches = next(
            (
                (handler, password)
                for handler, id_matches, password in matches
                if id_matches
            ),
            (None, False),
        )
        if owner is None:
            raise self._rejection(
                self.unattributed,
                api_mode,
                request.path,
                RejectionReason.UNKNOWN_STATION,
            )
        raise self._rejection(
            owner.rejected,
            api_mode,
            request.path,
            RejectionReason.WRONG_PROTOCOL
            if password_matches
            else RejectionReason.WRONG_PASSWORD,
        )

    @staticmethod
    def _rejection(
        rejected: PwsWslinkRejectedRequests,
        api_mode: ApiMode,
        endpoint: str,
        reason: RejectionReason,
    ) -> HTTPUnauthorized:
        """Record and log a rejected request, and return the error refusing it.

        Refusing it with HTTPUnauthorized lets the Home Assistant IP ban
        middleware throttle brute-force attempts.
        """
        rejected.record(endpoint, reason)
        _LOGGER.error("Unauthorised %s request on %s (%s)", api_mode, endpoint, reason)
        return HTTPUnauthorized()


# Router shared by every station, created with the HTTP views it serves.
DATA_ROUTER: Final = HassKey[PwsWslinkRouter](f"{DOMAIN}_router")


class PwsWslinkView(HomeAssistantView):
    """Expose one station endpoint through the Home Assistant HTTP component.

    Authentication is disabled at HTTP level because weather stations only
    support their own station id/password scheme and cannot present a Home
    Assistant access token. Credentials carried by the payload are verified
    with a constant-time comparison before any data is processed, and rejected
    requests raise HTTPUnauthorized so the Home Assistant IP ban middleware can
    throttle brute-force attempts.
    """

    requires_auth = False
    cors_allowed = False

    def __init__(self, router: PwsWslinkRouter, url: str, api_mode: ApiMode) -> None:
        """Initialize the view bound to a single endpoint."""
        self._router = router
        self._api_mode = api_mode
        self.url = url
        self.name = f"api:{DOMAIN}:{api_mode}"

    async def get(self, request: Request) -> Response:
        """Handle a payload pushed as query parameters."""
        return await self._router.async_dispatch(self._api_mode, request)

    async def post(self, request: Request) -> Response:
        """Handle a payload pushed as a form body."""
        return await self._router.async_dispatch(self._api_mode, request)

"""Tests for the Weather Station helpers."""

from types import SimpleNamespace
from typing import Any

from custom_components.pws_wslink.const import (
    OUTSIDE_HUMIDITY,
    OUTSIDE_TEMP,
    WIND_SPEED,
)
from custom_components.pws_wslink.helpers import (
    chill_index,
    ha_https_enabled,
    heat_index,
    is_placeholder_credential,
    to_int,
)
import pytest


@pytest.mark.parametrize(
    ("temperature", "humidity", "expected"),
    [
        (70, 50, 69.05),
        (95, 50, 105.22),
        (90, 10, 86.54),
        (85, 90, 101.78),
        ("", 50, None),
    ],
    ids=["simple", "regression", "dry_adjustment", "humid_adjustment", "missing"],
)
def test_heat_index(temperature: Any, humidity: Any, expected: float | None) -> None:
    """Test the heat index against the values of the NWS tables."""
    assert (
        heat_index({OUTSIDE_TEMP: temperature, OUTSIDE_HUMIDITY: humidity}) == expected
    )


@pytest.mark.parametrize(
    ("temperature", "wind", "expected"),
    [(30, 10, 21.21), (30, 2, 30.0), (60, 10, 60.0), (30, None, None)],
    ids=["cold_wind", "calm", "mild", "missing"],
)
def test_chill_index(temperature: Any, wind: Any, expected: float | None) -> None:
    """Test the wind chill against the values of the NWS tables."""
    assert chill_index({OUTSIDE_TEMP: temperature, WIND_SPEED: wind}) == expected


@pytest.mark.parametrize(
    ("internal", "external", "certificate", "expected"),
    [
        ("https://ha.local:8123", None, None, True),
        (None, "HTTPS://ha.example.com", None, True),
        ("http://ha.local:8123", None, "/ssl/fullchain.pem", True),
        ("http://ha.local:8123", "http://ha.example.com", None, False),
    ],
    ids=["internal", "external", "certificate", "plain"],
)
def test_ha_https_enabled(
    internal: str | None, external: str | None, certificate: str | None, expected: bool
) -> None:
    """Test the detection of a Home Assistant reachable over HTTPS."""
    hass = SimpleNamespace(
        config=SimpleNamespace(internal_url=internal, external_url=external),
        http=SimpleNamespace(ssl_certificate=certificate),
    )

    assert ha_https_enabled(hass) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", True),
        ("Station ID", True),
        (" _station-key_ ", True),
        ("WS-TEST-0001", False),
    ],
)
def test_is_placeholder_credential(value: str, expected: bool) -> None:
    """Test the detection of credentials left to a placeholder label."""
    assert is_placeholder_credential(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("12", 12), ("12.7", 12), (3.9, 3), ("", None), (None, None), ("abc", None)],
)
def test_to_int(value: Any, expected: int | None) -> None:
    """Test the conversion of payload values to integers."""
    assert to_int(value) == expected

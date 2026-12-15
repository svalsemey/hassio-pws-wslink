"""Tests for the stabilization of the lightning values."""

from datetime import UTC, datetime
from typing import Any

from custom_components.pws_wslink.const import (
    LIGHTNING_DISTANCE,
    LIGHTNING_STRIKE_COUNT_DURING_1_DAY,
    LIGHTNING_STRIKE_COUNT_LAST_HOUR,
    LIGHTNING_STRIKE_TIME,
)
from custom_components.pws_wslink.lightning import LightningTracker
from freezegun.api import FrozenDateTimeFactory
import pytest

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
STRIKE = datetime(2026, 12, 15, 11, 30, tzinfo=UTC)


def _payload(minutes: str, distance: str, last_hour: str, day: str) -> dict[str, Any]:
    """Return the remapped lightning keys of one payload."""
    return {
        LIGHTNING_STRIKE_TIME: minutes,
        LIGHTNING_DISTANCE: distance,
        LIGHTNING_STRIKE_COUNT_LAST_HOUR: last_hour,
        LIGHTNING_STRIKE_COUNT_DURING_1_DAY: day,
    }


def _apply(tracker: LightningTracker, data: dict[str, Any]) -> tuple[Any, Any]:
    """Apply one payload and return the strike time and distance it publishes."""
    tracker.apply(data)
    return data[LIGHTNING_STRIKE_TIME], data[LIGHTNING_DISTANCE]


@pytest.fixture(autouse=True)
def frozen_time(freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    """Freeze the time the elapsed minutes are counted from."""
    freezer.move_to(NOW)
    return freezer


def test_strikes(freezer: FrozenDateTimeFactory) -> None:
    """Test which payloads are accepted as a new strike."""
    tracker = LightningTracker()
    assert _apply(tracker, _payload("30", "8", "3", "7")) == (STRIKE, 8)

    # The elapsed time grows with the clock: the same strike, whatever distance.
    freezer.tick(60)
    assert _apply(tracker, _payload("31", "5", "3", "7")) == (STRIKE, 8)

    # A counter grew: another strike, too close to the last one to be dated apart.
    assert _apply(tracker, _payload("31", "5", "4", "8")) == (STRIKE, 5)

    # Counters rolling over their window are not a strike.
    assert _apply(tracker, _payload("31", "9", "2", "8")) == (STRIKE, 5)

    # A strike time further than the rounding allows is a new strike.
    assert _apply(tracker, _payload("0", "3", "2", "8")) == (
        datetime(2026, 12, 15, 12, 1, tzinfo=UTC),
        3,
    )


@pytest.mark.parametrize(
    "payload",
    [
        _payload("9999", "", "0", "0"),
        _payload("", "", "", ""),
        _payload("0", "1", "0", "0"),
        _payload("-1", "1", "4", "8"),
    ],
    ids=["unknown", "empty", "rebooted", "negative"],
)
def test_ignored_payloads(payload: dict[str, Any]) -> None:
    """Test that payloads without a plausible strike keep the last one."""
    tracker = LightningTracker()
    _apply(tracker, _payload("30", "8", "3", "7"))

    assert _apply(tracker, payload) == (STRIKE, 8)


def test_keys_not_reported() -> None:
    """Test that a payload without lightning keys is not given any."""
    tracker = LightningTracker()
    _apply(tracker, _payload("30", "8", "3", "7"))
    data: dict[str, Any] = {}

    tracker.apply(data)

    assert not data

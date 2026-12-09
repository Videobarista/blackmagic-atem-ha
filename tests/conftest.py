"""Shared fixtures for the Blackmagic ATEM tests.

The fake client is fed with real (sanitized) captures of the initial state
dump of an ATEM Mini Extreme and an ATEM 2 M/E Production Studio 4K.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.blackmagic_atem.atem import AtemConnectionError, AtemState
from custom_components.blackmagic_atem.const import (
    CONF_HOST,
    CONF_PORT,
    CONF_SECTIONS,
    DOMAIN,
    SECTION_SWITCHING,
)

FIXTURES = Path(__file__).parent / "fixtures"
HOST = "192.0.2.10"
PORT = 9910
MINI_UID = "0123456789abcdef0123456789abcdef"
PS4K_UID = "7c2e0d080c80"


def load_capture(name: str) -> list[tuple[str, bytes]]:
    """Load a capture fixture as (command, data) tuples."""
    raw = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return [(command, bytes.fromhex(data)) for command, data in raw]


def state_from_capture(name: str) -> AtemState:
    """Build a switcher state from a capture."""
    state = AtemState()
    for command, data in load_capture(name):
        state.apply(command, data)
    return state


class FakeClient:
    """Stands in for AtemClient: same API, state from a capture."""

    instances: list[FakeClient] = []
    capture = "mini_extreme"
    reachable = True
    error: Exception | None = None

    def __init__(
        self,
        host: str,
        port: int = PORT,
        *,
        on_change: Callable[[set[Any]], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        self.host = host
        self.port = port
        self.state = AtemState()
        self.last_error: str | None = None
        self.stats: dict[str, int] = {"packets_in": 0}
        self.sent: list[bytes] = []
        self.connects = 0
        self._connected = False
        self._on_change = on_change
        self._on_disconnect = on_disconnect
        FakeClient.instances.append(self)

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self.connects += 1
        if FakeClient.error is not None:
            raise FakeClient.error
        if not FakeClient.reachable:
            raise AtemConnectionError("no answer")
        self.state = state_from_capture(FakeClient.capture)
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    def send(self, *commands: bytes) -> None:
        if not self._connected:
            raise AtemConnectionError("not connected")
        self.sent.extend(commands)

    # -- test helpers --------------------------------------------------------

    def push(self, command: str, data: bytes) -> None:
        """Simulate the switcher sending one command."""
        changes = self.state.apply(command, data)
        if changes and self._on_change is not None:
            self._on_change(changes)

    def drop(self, reason: str = "test") -> None:
        """Simulate losing the session."""
        self._connected = False
        if self._on_disconnect is not None:
            self._on_disconnect(reason)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Allow Home Assistant to load the integration from custom_components."""
    return


@pytest.fixture(autouse=True)
def fake_client() -> Generator[type[FakeClient]]:
    """Replace the real client everywhere; reset the fake's knobs per test."""
    FakeClient.instances = []
    FakeClient.capture = "mini_extreme"
    FakeClient.reachable = True
    FakeClient.error = None
    with (
        patch("custom_components.blackmagic_atem.hub.AtemClient", FakeClient),
        patch("custom_components.blackmagic_atem.config_flow.AtemClient", FakeClient),
    ):
        yield FakeClient


@pytest.fixture
def no_mdns() -> Generator[Any]:
    """The switcher does not answer the unicast mDNS question."""
    with patch(
        "custom_components.blackmagic_atem.config_flow.async_query_service_info",
        return_value=None,
    ) as query:
        yield query


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A config entry for the Mini Extreme capture."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="ATEM Mini Extreme",
        data={CONF_HOST: HOST, CONF_PORT: PORT},
        options={CONF_SECTIONS: [SECTION_SWITCHING]},
        unique_id=MINI_UID,
    )


@pytest.fixture
def mock_setup_entry() -> Generator[Any]:
    """Skip real setup when the config flow creates an entry."""
    with patch(
        "custom_components.blackmagic_atem.async_setup_entry", return_value=True
    ) as setup_entry:
        yield setup_entry

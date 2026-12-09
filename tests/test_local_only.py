"""The integration only talks to the configured switcher.

The runtime half of the "Local only" badge: the real protocol client runs
against a simulated switcher, and every socket the integration opens during
the config flow, setup and commands is recorded. All of them must be UDP
sockets connected to the host entered in the config flow (port 9910 for the
ATEM session, 5353 for the unique id question to the switcher itself). The
static half is scripts/check_local_only.py, which is tested here as well.
"""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
import shutil
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.blackmagic_atem.atem import AtemClient
from custom_components.blackmagic_atem.const import DOMAIN, SECTION_SWITCHING
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import HOST, PORT
from .test_client import FakeSwitcher

ROOT = Path(__file__).resolve().parents[1]


class _SilentMdns:
    """The switcher's mDNS port, not answering (forces the full lookup path)."""

    def sendto(self, data: bytes, addr: Any = None) -> None:
        return None

    def close(self) -> None:
        return None


def _load_checker() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_local_only", ROOT / "scripts" / "check_local_only.py"
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_all_traffic_goes_to_the_switcher(hass: HomeAssistant) -> None:
    """Config flow, setup and commands only reach the configured switcher."""
    opened: list[tuple[Any, dict[str, Any]]] = []
    loop = asyncio.get_running_loop()

    async def create(factory: Any, **kwargs: Any) -> Any:
        opened.append((kwargs.get("remote_addr"), kwargs))
        protocol = factory()
        if kwargs.get("remote_addr", (None, None))[1] == 5353:
            return _SilentMdns(), protocol
        switcher = FakeSwitcher(capture="production_studio_4k")
        switcher.protocol = protocol
        return switcher, protocol

    with (
        patch("custom_components.blackmagic_atem.hub.AtemClient", AtemClient),
        patch("custom_components.blackmagic_atem.config_flow.AtemClient", AtemClient),
        patch.object(loop, "create_datagram_endpoint", create),
        patch("custom_components.blackmagic_atem.atem.client.WATCHDOG_INTERVAL", 3600),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data={"host": HOST, "port": PORT}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"sections": [SECTION_SWITCHING]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.state is ConfigEntryState.LOADED

        cut = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{entry.unique_id}_me1_cut")
        await hass.services.async_call("button", "press", {"entity_id": cut}, blocking=True)
        await hass.config_entries.async_unload(entry.entry_id)

    assert opened, "no sockets recorded"
    for remote, kwargs in opened:
        assert remote in ((HOST, PORT), (HOST, 5353))
        assert not set(kwargs) - {"remote_addr"}
    assert (HOST, 5353) in [remote for remote, _kwargs in opened]


def test_static_check_passes() -> None:
    """The badge's script finds nothing in the integration."""
    assert _load_checker().main(["check_local_only.py"]) == 0


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("import socket\n", "imports socket"),
        ("import aiohttp\n", "imports aiohttp"),
        ("x = 'https://example.com/api'\n", "hard-coded address"),
        ("x = '8.8.8.8'\n", "hard-coded IP address"),
        ("async def f(loop):\n    await loop.create_server(None)\n", "listens"),
        (
            "async def f(loop):\n    await loop.create_datagram_endpoint(None, remote_addr=1)\n",
            "outside",
        ),
    ],
)
def test_static_check_catches_problems(tmp_path: Path, code: str, expected: str) -> None:
    """The script flags network code that could reach anything else."""
    integration = tmp_path / "blackmagic_atem"
    shutil.copytree(ROOT / "custom_components" / "blackmagic_atem", integration)
    (integration / "extra.py").write_text(code, encoding="utf-8")
    checker = _load_checker()
    problems = [
        problem
        for path in integration.rglob("*.py")
        for problem in checker.check_source(path, path.name)
    ]
    assert any(expected in problem for problem in problems)


def test_static_check_datagram_rules(tmp_path: Path) -> None:
    """A listening or broadcasting datagram endpoint is refused even in client.py."""
    integration = tmp_path / "blackmagic_atem"
    shutil.copytree(ROOT / "custom_components" / "blackmagic_atem", integration)
    client = integration / "atem" / "client.py"
    client.write_text(
        client.read_text(encoding="utf-8")
        + "\n\nasync def _bad(loop):\n"
        + "    await loop.create_datagram_endpoint(None, local_addr=('0.0.0.0', 9910))\n",
        encoding="utf-8",
    )
    checker = _load_checker()
    problems = checker.check_source(client, "client.py")
    assert any("must be connected" in problem for problem in problems)
    assert checker.main(["check_local_only.py", str(integration)]) == 1

"""Tests for the unicast DNS-SD unique id lookup."""

from __future__ import annotations

import asyncio
import struct
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.blackmagic_atem.atem import (
    async_query_service_info,
    is_atem_service,
    unique_id_from_properties,
)
from custom_components.blackmagic_atem.atem.discovery import build_query, parse_records


def _name(name: str) -> bytes:
    out = b""
    for label in name.split("."):
        out += bytes([len(label)]) + label.encode()
    return out + b"\0"


def _record(name: bytes, record_type: int, data: bytes) -> bytes:
    return name + struct.pack(">HHIH", record_type, 1, 120, len(data)) + data


def _txt(*items: str) -> bytes:
    return b"".join(bytes([len(i)]) + i.encode() for i in items)


def _response(query_id: int, records: list[bytes]) -> bytes:
    return struct.pack(">HHHHHH", query_id, 0x8400, 0, len(records), 0, 0) + b"".join(records)


PS4K = "IV ATEM._blackmagic._tcp.local"


def test_is_atem_service() -> None:
    """Only the ATEM service types (and class) count."""
    assert is_atem_service("_switcher_ctrl._udp.local.", {})
    assert is_atem_service("_blackmagic._tcp.local.", {"class": "AtemSwitcher"})
    assert not is_atem_service("_blackmagic._tcp.local.", {"class": "HyperDeck"})
    assert not is_atem_service("_hyperdeck_ctrl._tcp.local.", {})
    assert unique_id_from_properties({"unique id": "7C2E0D080C80"}) == "7c2e0d080c80"
    assert unique_id_from_properties({}) is None


def test_parse_records_with_compression() -> None:
    """PTR targets via name pointers and TXT items are decoded."""
    service = _name("_blackmagic._tcp.local")
    message = _response(1, [_record(service, 12, b"\x02IV\xc0\x0c")])
    records = parse_records(message)
    assert records == [("_blackmagic._tcp.local", 12, "IV._blackmagic._tcp.local")]


@pytest.mark.parametrize(
    "message",
    [
        b"\x00" * 5,
        _response(1, [b"\xc0"]),
        _response(1, [b"\xc0\x0c"]),
        _response(1, [_name("a") + b"\x00\x0c"]),
        _response(1, [_name("a") + struct.pack(">HHIH", 16, 1, 0, 50) + b"x"]),
    ],
)
def test_parse_records_rejects_garbage(message: bytes) -> None:
    """Truncated data and pointer loops raise ValueError."""
    with pytest.raises((ValueError, struct.error)):
        parse_records(message)


def test_build_query_rejects_bad_label() -> None:
    """Empty labels cannot be encoded."""
    with pytest.raises(ValueError):
        build_query(1, [("a..b", 12)])


class _Device:
    """Answers DNS-SD questions like an ATEM 2 M/E Production Studio 4K."""

    def __init__(self, protocol: Any, txt_in_first_answer: bool) -> None:
        self.protocol = protocol
        self.txt_in_first_answer = txt_in_first_answer
        self.queries: list[bytes] = []

    def sendto(self, data: bytes, addr: Any = None) -> None:
        self.queries.append(data)
        query_id = struct.unpack_from(">H", data)[0]
        records = []
        if b"\x07IV ATEM" in data:
            txt = _txt("class=AtemSwitcher", "unique id=7c2e0d080c80", "name=Studio")
            records.append(_record(_name(PS4K), 16, txt))
        elif b"_blackmagic" in data:
            records.append(_record(_name("_blackmagic._tcp.local"), 12, _name(PS4K)))
            if self.txt_in_first_answer:
                txt = _txt("class=AtemSwitcher", "unique id=7C2E0D080C80")
                records.append(_record(_name(PS4K), 16, txt))
        if records:
            message = _response(query_id, records)
            asyncio.get_running_loop().call_soon(self.protocol.datagram_received, message, None)
            asyncio.get_running_loop().call_soon(self.protocol.datagram_received, b"\x00", None)

    def close(self) -> None:
        return None


@pytest.mark.parametrize("txt_in_first_answer", [True, False])
async def test_query_service_info(txt_in_first_answer: bool) -> None:
    """The unique id comes from the device's own TXT record."""
    loop = asyncio.get_running_loop()
    devices: list[_Device] = []

    async def create(factory: Any, remote_addr: Any = None, **kwargs: Any) -> Any:
        assert remote_addr == ("192.0.2.11", 5353)
        protocol = factory()
        devices.append(_Device(protocol, txt_in_first_answer))
        return devices[-1], protocol

    with patch.object(loop, "create_datagram_endpoint", create):
        info = await async_query_service_info("192.0.2.11", answer_time=0.2)
    assert info is not None
    assert info.unique_id == "7c2e0d080c80"
    assert len(devices[0].queries) == (1 if txt_in_first_answer else 2)


async def test_query_service_info_silence() -> None:
    """No answer (or no socket) gives None quickly."""
    loop = asyncio.get_running_loop()

    class _Silent:
        def sendto(self, data: bytes, addr: Any = None) -> None:
            return None

        def close(self) -> None:
            return None

    async def create(factory: Any, **kwargs: Any) -> Any:
        return _Silent(), factory()

    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no route")

    with patch.object(loop, "create_datagram_endpoint", create):
        assert await async_query_service_info("192.0.2.11", answer_time=0.05) is None
    with patch.object(loop, "create_datagram_endpoint", broken):
        assert await async_query_service_info("192.0.2.11") is None

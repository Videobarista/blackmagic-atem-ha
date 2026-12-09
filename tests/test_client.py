"""Tests for the UDP session client against a simulated switcher."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.blackmagic_atem.atem import (
    AtemClient,
    AtemConnectionError,
    AtemError,
    AtemRefusedError,
    client as client_module,
    commands,
)
from custom_components.blackmagic_atem.atem.packets import (
    FLAG_ACK_REPLY,
    FLAG_ACK_REQUEST,
    FLAG_NEW_SESSION,
    FLAG_RETRANSMIT,
    FLAG_RETRANSMIT_REQUEST,
    HELLO,
    build_command,
    build_packet,
    pack_payloads,
    parse_packet,
)

from .conftest import load_capture

SESSION = 0x8123


class FakeSwitcher:
    """Plays the switcher side over a fake transport."""

    def __init__(
        self,
        *,
        accept: int | None = 2,
        dump: bool = True,
        ack: bool = True,
        capture: str = "mini_extreme",
    ) -> None:
        self.capture = capture
        self.accept = accept
        self.dump = dump
        self.ack = ack
        self.protocol: Any = None
        self.sent: list[bytes] = []
        self.closed = False
        self.remote: Any = None
        self.next_id = 1

    # Transport API used by the client.
    def sendto(self, data: bytes, addr: Any = None) -> None:
        self.sent.append(data)
        if data == HELLO:
            self.next_id, self.closed = 1, False
            if self.accept is not None:
                payload = bytes([self.accept, 0, 0, 0, 0, 0, 0, 0])
                reply = build_packet(FLAG_NEW_SESSION, 0x53AB, payload=payload)
                asyncio.get_running_loop().call_soon(self.deliver, reply)
            return
        packet = parse_packet(data)
        if packet.has(FLAG_ACK_REPLY) and packet.ack_id == 0 and self.dump and self.next_id == 1:
            commands_ = [build_command(n, d) for n, d in load_capture(self.capture)]
            loop = asyncio.get_running_loop()
            for payload in pack_payloads(commands_):
                loop.call_soon(self.reliable, payload)
        if packet.has(FLAG_ACK_REQUEST) and self.ack:
            self.deliver(build_packet(FLAG_ACK_REPLY, SESSION, ack_id=packet.packet_id))

    def close(self) -> None:
        self.closed = True
        self.protocol.connection_lost(None)

    # Switcher side helpers.
    def deliver(self, data: bytes) -> None:
        self.protocol.datagram_received(data, ("192.0.2.10", 9910))

    def reliable(self, payload: bytes = b"", packet_id: int | None = None) -> int:
        if self.closed:
            return 0
        if packet_id is None:
            packet_id = self.next_id
            self.next_id += 1
        self.deliver(build_packet(FLAG_ACK_REQUEST, SESSION, packet_id=packet_id, payload=payload))
        return packet_id

    def acks(self) -> list[int]:
        return [
            parse_packet(d).ack_id
            for d in self.sent
            if d != HELLO and parse_packet(d).has(FLAG_ACK_REPLY)
        ]


@pytest.fixture
def switcher() -> FakeSwitcher:
    return FakeSwitcher()


@pytest.fixture
async def endpoint(switcher: FakeSwitcher) -> Any:
    """Patch the event loop's datagram endpoint to talk to the fake switcher."""

    async def create(factory: Any, remote_addr: Any = None, **kwargs: Any) -> Any:
        switcher.protocol = factory()
        switcher.remote = remote_addr
        return switcher, switcher.protocol

    loop = asyncio.get_running_loop()
    with patch.object(loop, "create_datagram_endpoint", create):
        yield switcher


@pytest.fixture(autouse=True)
def fast() -> Any:
    with (
        patch.object(client_module, "WATCHDOG_INTERVAL", 0.01),
        patch.object(client_module, "RESEND_AFTER", 0.01),
    ):
        yield


async def test_connect_and_state(endpoint: FakeSwitcher) -> None:
    """Hello, full dump, acks; the state is complete."""
    client = AtemClient("192.0.2.10")
    await client.connect()
    assert client.connected
    assert endpoint.remote == ("192.0.2.10", 9910)
    assert client.state.product_name == "ATEM Mini Extreme"
    assert endpoint.acks()[-1] == endpoint.next_id - 1
    with pytest.raises(AtemError):
        await client.connect()
    await client.disconnect()
    assert endpoint.closed
    assert not client.connected
    await client.connect()
    assert client.connected
    await client.disconnect()


async def test_no_answer(endpoint: FakeSwitcher) -> None:
    """Nobody home: three hellos, then an error."""
    endpoint.accept = None
    client = AtemClient("192.0.2.10", hello_timeout=0.01)
    with pytest.raises(AtemConnectionError):
        await client.connect()
    assert endpoint.sent.count(HELLO) == 3
    assert endpoint.closed


async def test_refused(endpoint: FakeSwitcher) -> None:
    """No free slot: the switcher answers with another code."""
    endpoint.accept = 3
    client = AtemClient("192.0.2.10")
    with pytest.raises(AtemRefusedError) as err:
        await client.connect()
    assert err.value.code == 3


async def test_no_initial_state(endpoint: FakeSwitcher) -> None:
    """A session without the InCm marker does not count as connected."""
    endpoint.dump = False
    client = AtemClient("192.0.2.10", init_timeout=0.05)
    with pytest.raises(AtemConnectionError):
        await client.connect()
    assert not client.connected


async def test_socket_error() -> None:
    """A host that cannot be resolved gives a connection error."""
    loop = asyncio.get_running_loop()

    async def create(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no route")

    with patch.object(loop, "create_datagram_endpoint", create):
        with pytest.raises(AtemConnectionError):
            await AtemClient("nowhere.invalid").connect()


async def test_send_and_ack(endpoint: FakeSwitcher) -> None:
    """Commands go out reliably and are cleared when acknowledged."""
    client = AtemClient("192.0.2.10")
    await client.connect()
    client.send(commands.cut(0))
    packet = parse_packet(endpoint.sent[-1])
    assert packet.has(FLAG_ACK_REQUEST)
    assert packet.payload == commands.cut(0)
    assert client._unacked == {}
    await client.disconnect()
    with pytest.raises(AtemConnectionError):
        client.send(commands.cut(0))


async def test_resend_then_give_up(endpoint: FakeSwitcher) -> None:
    """Unacknowledged packets are resent, and the session dies when it never acks."""
    lost: list[str] = []
    client = AtemClient("192.0.2.10", on_disconnect=lost.append)
    await client.connect()
    endpoint.ack = False
    client.send(commands.cut(0))
    for _ in range(100):
        endpoint.reliable()  # keep the session alive
        await asyncio.sleep(0.01)
        if lost:
            break
    retransmits = [d for d in endpoint.sent if d != HELLO and parse_packet(d).has(FLAG_RETRANSMIT)]
    assert retransmits
    await asyncio.sleep(0)
    assert lost == ["the switcher stopped acknowledging"]
    assert not client.connected


async def test_session_timeout(endpoint: FakeSwitcher) -> None:
    """Silence from the switcher ends the session."""
    lost: list[str] = []
    client = AtemClient("192.0.2.10", on_disconnect=lost.append, session_timeout=0.05)
    await client.connect()
    for _ in range(50):
        await asyncio.sleep(0.01)
        if lost:
            break
    assert lost and "no data" in lost[0]
    assert endpoint.closed


async def test_ordering_and_garbage(endpoint: FakeSwitcher) -> None:
    """Out-of-order packets are reordered; duplicates and junk are counted."""
    changes: list[set[Any]] = []
    client = AtemClient("192.0.2.10", on_change=changes.append)
    await client.connect()
    first = endpoint.next_id
    endpoint.next_id += 2
    second = build_command("PrvI", bytes([0, 0, 0, 2]) + bytes(4))
    third = build_command("PrvI", bytes([0, 0, 0, 3]) + bytes(4))
    endpoint.reliable(third, packet_id=first + 1)
    assert client.state.preview[0] != 3
    endpoint.reliable(second, packet_id=first)
    assert client.state.preview[0] == 3
    assert client.stats["out_of_order"] == 1
    endpoint.reliable(second, packet_id=first)
    assert client.stats["duplicates"] == 1
    endpoint.reliable(b"\x00\x05\x00", packet_id=first + 2)
    endpoint.reliable(build_command("PrgI", b"\x00"), packet_id=first + 3)
    endpoint.reliable(packet_id=first + 1000)
    endpoint.deliver(b"\x00\x01")
    assert client.stats["malformed"] == 2
    assert client.stats["decode_errors"] == 1
    assert client.stats["out_of_window"] == 1
    assert {("preview", 0)} in changes
    await client.disconnect()


async def test_change_callback_errors_are_contained(
    endpoint: FakeSwitcher, caplog: pytest.LogCaptureFixture
) -> None:
    """A failing listener is logged; the session keeps running."""

    def broken(changes: set[Any]) -> None:
        raise RuntimeError("listener bug")

    client = AtemClient("192.0.2.10", on_change=broken)
    await client.connect()
    endpoint.reliable(build_command("PrvI", bytes([0, 0, 0, 7]) + bytes(4)))
    assert "listener bug" in caplog.text
    assert client.connected
    # Only the first one gets a traceback: no log flood.
    endpoint.reliable(build_command("PrvI", bytes([0, 0, 0, 8]) + bytes(4)))
    assert caplog.text.count("RuntimeError: listener bug") == 1
    await client.disconnect()


async def test_retransmit_request(endpoint: FakeSwitcher) -> None:
    """The switcher can ask for our packets again."""
    client = AtemClient("192.0.2.10")
    await client.connect()
    endpoint.ack = False
    client.send(commands.cut(0))
    count = len(endpoint.sent)
    endpoint.deliver(
        build_packet(FLAG_RETRANSMIT_REQUEST, SESSION, packet_id=0)[:6]
        + (1).to_bytes(2, "big")
        + bytes(4)
    )
    assert len(endpoint.sent) > count
    await client.disconnect()


async def test_transport_lost(endpoint: FakeSwitcher) -> None:
    """The OS closing the socket ends the session."""
    lost: list[str] = []
    client = AtemClient("192.0.2.10", on_disconnect=lost.append)
    await client.connect()
    client._error_received(OSError("port unreachable"))
    endpoint.protocol.connection_lost(OSError("gone"))
    await asyncio.sleep(0)
    assert lost and "socket closed" in lost[0]

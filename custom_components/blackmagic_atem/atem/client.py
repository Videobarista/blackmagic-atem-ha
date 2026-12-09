"""Asyncio client for one ATEM switcher session (UDP port 9910).

The switcher pushes all state: on connect it sends a full dump (ending with
"InCm"), afterwards only changes, plus an empty keepalive packet about every
half second. We acknowledge every reliable packet; a session that hears
nothing for 5 seconds is dead on both sides, so there is no goodbye message.

Only one UDP socket is used, connected to the configured switcher: the
operating system drops datagrams from any other address.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import Any

from .packets import (
    FLAG_ACK_REPLY,
    FLAG_ACK_REQUEST,
    FLAG_NEW_SESSION,
    FLAG_RETRANSMIT_REQUEST,
    HELLO,
    HELLO_ACCEPTED,
    PACKET_ID_MODULO,
    Packet,
    ProtocolError,
    build_ack,
    build_packet,
    mark_retransmit,
    pack_payloads,
    parse_packet,
    split_commands,
)
from .state import AtemState, ChangeKey

_LOGGER = logging.getLogger(__name__)

DEFAULT_PORT = 9910
HELLO_TIMEOUT = 1.0
HELLO_ATTEMPTS = 3
INIT_TIMEOUT = 10.0
SESSION_TIMEOUT = 5.0
RESEND_AFTER = 0.25
MAX_SENDS = 10
WATCHDOG_INTERVAL = 0.25
MAX_REORDER = 256
MAX_UNACKED = 256
_HALF = PACKET_ID_MODULO // 2


class AtemError(Exception):
    """Base error of the ATEM client."""


class AtemConnectionError(AtemError):
    """The switcher cannot be reached or the session was lost."""


class AtemRefusedError(AtemConnectionError):
    """The switcher refused the session (usually: no free client slot)."""

    def __init__(self, code: int | None) -> None:
        super().__init__(f"switcher refused the connection (code {code})")
        self.code = code


class _DatagramProtocol(asyncio.DatagramProtocol):
    def __init__(self, client: AtemClient) -> None:
        self._client = client

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self._client._datagram_received(data)

    def error_received(self, exc: Exception) -> None:
        self._client._error_received(exc)

    def connection_lost(self, exc: Exception | None) -> None:
        self._client._transport_lost(exc)


class AtemClient:
    """One session with one switcher."""

    def __init__(
        self,
        host: str,
        port: int = DEFAULT_PORT,
        *,
        on_change: Callable[[set[ChangeKey]], None] | None = None,
        on_disconnect: Callable[[str], None] | None = None,
        hello_timeout: float = HELLO_TIMEOUT,
        hello_attempts: int = HELLO_ATTEMPTS,
        init_timeout: float = INIT_TIMEOUT,
        session_timeout: float = SESSION_TIMEOUT,
    ) -> None:
        self.host = host
        self.port = port
        self.state = AtemState()
        self.last_error: str | None = None
        self.stats: dict[str, int] = {}
        self._on_change = on_change
        self._callback_error_logged = False
        self._on_disconnect = on_disconnect
        self._hello_timeout = hello_timeout
        self._hello_attempts = hello_attempts
        self._init_timeout = init_timeout
        self._session_timeout = session_timeout
        self._loop: asyncio.AbstractEventLoop | None = None
        self._transport: asyncio.DatagramTransport | None = None
        self._closing_transport = False
        self._connected = False
        self._hello: asyncio.Future[int | None] | None = None
        self._init: asyncio.Future[None] | None = None
        self._watchdog: asyncio.Task[None] | None = None
        self._reset_session()

    # -- public API ----------------------------------------------------------

    @property
    def connected(self) -> bool:
        """True while a session is up and the initial state is complete."""
        return self._connected

    async def connect(self) -> None:
        """Open a session and wait for the full state. Raises AtemConnectionError."""
        if self._transport is not None:
            raise AtemError("already connected")
        loop = asyncio.get_running_loop()
        self._loop = loop
        self.state = AtemState()
        self.last_error = None
        self._reset_session()
        self._closing_transport = False
        try:
            transport, _protocol = await loop.create_datagram_endpoint(
                lambda: _DatagramProtocol(self), remote_addr=(self.host, self.port)
            )
        except OSError as err:
            raise AtemConnectionError(
                f"cannot open a UDP socket to {self.host}:{self.port}: {err}"
            ) from err
        self._transport = transport
        try:
            await self._handshake(loop)
        except BaseException:
            self._close_transport()
            raise
        self._connected = True
        self._callback_error_logged = False
        self._watchdog = loop.create_task(self._watchdog_loop())

    async def disconnect(self) -> None:
        """Close the session (the switcher frees the slot after ~5 s)."""
        was_connected = self._connected
        self._connected = False
        watchdog, self._watchdog = self._watchdog, None
        if watchdog is not None and watchdog is not asyncio.current_task():
            watchdog.cancel()
            await asyncio.gather(watchdog, return_exceptions=True)
        self._close_transport()
        self._fail_waiters(AtemConnectionError("closed"))
        if was_connected:
            _LOGGER.debug("Closed session with %s", self.host)

    def send(self, *commands: bytes) -> None:
        """Send commands reliably (resent until acknowledged)."""
        if not self._connected or self._transport is None or self._loop is None:
            raise AtemConnectionError("not connected")
        for payload in pack_payloads(list(commands)):
            if len(self._unacked) >= MAX_UNACKED:
                raise AtemError("too many unacknowledged packets")
            packet_id = self._next_id
            self._next_id = (packet_id + 1) % PACKET_ID_MODULO
            packet = build_packet(
                FLAG_ACK_REQUEST, self._session, packet_id=packet_id, payload=payload
            )
            self._unacked[packet_id] = [packet, self._loop.time(), 1]
            self._send_raw(packet)

    # -- session internals -----------------------------------------------------

    def _reset_session(self) -> None:
        self._session = 0
        self._last_rx_id = 0
        self._last_rx_time = 0.0
        self._next_id = 1
        self._reorder: dict[int, Packet] = {}
        self._unacked: dict[int, list[Any]] = {}
        self.stats = {
            "packets_in": 0,
            "packets_out": 0,
            "resends": 0,
            "malformed": 0,
            "decode_errors": 0,
            "out_of_order": 0,
            "duplicates": 0,
            "out_of_window": 0,
        }

    async def _handshake(self, loop: asyncio.AbstractEventLoop) -> None:
        self._hello = loop.create_future()
        # Created up front: the dump can arrive before this coroutine resumes.
        self._init = loop.create_future()
        for _attempt in range(self._hello_attempts):
            self._send_raw(HELLO)
            done, _pending = await asyncio.wait({self._hello}, timeout=self._hello_timeout)
            if done:
                break
        if not self._hello.done():
            raise AtemConnectionError(f"no answer from {self.host}:{self.port}")
        code = self._hello.result()
        if code != HELLO_ACCEPTED:
            raise AtemRefusedError(code)
        done, _pending = await asyncio.wait({self._init}, timeout=self._init_timeout)
        if not done:
            raise AtemConnectionError(
                f"no complete state from {self.host} within {self._init_timeout:.0f} s"
            )
        self._init.result()

    def _send_raw(self, data: bytes) -> None:
        if self._transport is None:
            return
        self._transport.sendto(data)
        self.stats["packets_out"] += 1

    def _datagram_received(self, data: bytes) -> None:
        self.stats["packets_in"] += 1
        try:
            packet = parse_packet(data)
        except ProtocolError as err:
            self.stats["malformed"] += 1
            _LOGGER.debug("Ignored datagram from %s: %s", self.host, err)
            return
        if self._loop is not None:
            self._last_rx_time = self._loop.time()

        if packet.has(FLAG_NEW_SESSION):
            if self._hello is not None and not self._hello.done():
                self._session = packet.session
                self._last_rx_id = packet.packet_id
                self._send_raw(build_ack(self._session, packet.packet_id))
                self._hello.set_result(packet.payload[0] if packet.payload else None)
            return
        if self._hello is None or not self._hello.done() or self._hello.cancelled():
            return

        self._session = packet.session
        if packet.has(FLAG_ACK_REPLY):
            self._handle_ack(packet.ack_id)
        if packet.has(FLAG_RETRANSMIT_REQUEST):
            self._handle_retransmit_request(packet.retransmit_from)
        if packet.has(FLAG_ACK_REQUEST):
            self._handle_reliable(packet)

    def _handle_ack(self, ack_id: int) -> None:
        for packet_id in list(self._unacked):
            if (ack_id - packet_id) % PACKET_ID_MODULO < _HALF:
                del self._unacked[packet_id]

    def _handle_retransmit_request(self, from_id: int) -> None:
        for packet_id, item in sorted(self._unacked.items()):
            if (packet_id - from_id) % PACKET_ID_MODULO < _HALF:
                self._send_raw(mark_retransmit(item[0]))
                self.stats["resends"] += 1

    def _handle_reliable(self, packet: Packet) -> None:
        distance = (packet.packet_id - self._last_rx_id) % PACKET_ID_MODULO
        changes: set[ChangeKey] = set()
        if distance == 1:
            changes |= self._process(packet)
            self._last_rx_id = packet.packet_id
            next_id = (self._last_rx_id + 1) % PACKET_ID_MODULO
            while next_id in self._reorder:
                changes |= self._process(self._reorder.pop(next_id))
                self._last_rx_id = next_id
                next_id = (next_id + 1) % PACKET_ID_MODULO
        elif distance == 0 or distance >= _HALF:
            self.stats["duplicates"] += 1
        elif distance <= MAX_REORDER:
            self.stats["out_of_order"] += 1
            if len(self._reorder) < MAX_REORDER:
                self._reorder[packet.packet_id] = packet
        else:
            self.stats["out_of_window"] += 1
        self._send_raw(build_ack(self._session, self._last_rx_id))

        if self.state.init_complete and self._init is not None and not self._init.done():
            self._init.set_result(None)
        if changes and self._connected and self._on_change is not None:
            try:
                self._on_change(changes)
            except Exception:
                # Once per session with the traceback, then quietly: a bug that
                # hits every packet must not flood the log.
                if not self._callback_error_logged:
                    self._callback_error_logged = True
                    _LOGGER.exception("Error while handling a state change from %s", self.host)
                else:
                    _LOGGER.debug("Error while handling a state change from %s", self.host)

    def _process(self, packet: Packet) -> set[ChangeKey]:
        try:
            commands = split_commands(packet.payload)
        except ProtocolError as err:
            self.stats["malformed"] += 1
            _LOGGER.debug("Ignored packet %d from %s: %s", packet.packet_id, self.host, err)
            return set()
        changes: set[ChangeKey] = set()
        for name, data in commands:
            try:
                changes |= self.state.apply(name, data)
            except ProtocolError as err:
                self.stats["decode_errors"] += 1
                _LOGGER.debug("Ignored command from %s: %s", self.host, err)
        return changes

    async def _watchdog_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while self._connected:
            await asyncio.sleep(WATCHDOG_INTERVAL)
            now = loop.time()
            if now - self._last_rx_time > self._session_timeout:
                self._lost(f"no data from the switcher for {self._session_timeout:.0f} s")
                return
            for item in self._unacked.values():
                if now - item[1] < RESEND_AFTER:
                    continue
                if item[2] >= MAX_SENDS:
                    self._lost("the switcher stopped acknowledging")
                    return
                item[1], item[2] = now, item[2] + 1
                self.stats["resends"] += 1
                self._send_raw(mark_retransmit(item[0]))

    def _lost(self, reason: str) -> None:
        if not self._connected:
            return
        self._connected = False
        self.last_error = reason
        watchdog, self._watchdog = self._watchdog, None
        if watchdog is not None and watchdog is not asyncio.current_task():
            watchdog.cancel()
        self._close_transport()
        self._fail_waiters(AtemConnectionError(reason))
        _LOGGER.debug("Session with %s lost: %s", self.host, reason)
        if self._on_disconnect is not None and self._loop is not None:
            self._loop.call_soon(self._on_disconnect, reason)

    def _close_transport(self) -> None:
        transport, self._transport = self._transport, None
        if transport is not None:
            self._closing_transport = True
            transport.close()

    def _fail_waiters(self, error: Exception) -> None:
        for future in (self._hello, self._init):
            if future is not None and not future.done():
                future.set_exception(error)
                # Retrieved here so asyncio does not warn when nobody waits.
                future.exception()

    def _error_received(self, exc: Exception) -> None:
        # ICMP errors (port unreachable, host down) on the connected socket.
        # The session timeout decides; this only helps debugging.
        _LOGGER.debug("Socket error from %s: %s", self.host, exc)

    def _transport_lost(self, exc: Exception | None) -> None:
        if self._closing_transport:
            self._closing_transport = False
            return
        self._transport = None
        self._lost(f"socket closed: {exc}")

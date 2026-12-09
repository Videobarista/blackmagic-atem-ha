"""ATEM UDP packet framing (header, commands).

Every datagram starts with a 12-byte header:

    bytes 0-1  flags (top 5 bits) + total length (low 11 bits)
    bytes 2-3  session id
    bytes 4-5  acknowledged packet id (when the ack-reply flag is set)
    bytes 6-7  first packet id to resend (when the retransmit-request flag is set)
    bytes 8-9  unused (the connect hello carries 0x003a here)
    bytes 10-11 packet id (when the ack-request flag is set)

The payload is a sequence of commands: a 2-byte length (header included),
2 unused bytes, a 4-character ASCII name and the command data.
"""

from __future__ import annotations

from dataclasses import dataclass
import struct

FLAG_ACK_REQUEST = 0x01
FLAG_NEW_SESSION = 0x02
FLAG_RETRANSMIT = 0x04
FLAG_RETRANSMIT_REQUEST = 0x08
FLAG_ACK_REPLY = 0x10

HEADER_LENGTH = 12
COMMAND_HEADER_LENGTH = 8
# The length field has 11 bits.
MAX_PACKET_LENGTH = 0x07FF
# Payload budget for packets we build ourselves (the ATEM uses ~1400 too).
MAX_PAYLOAD = 1400
PACKET_ID_MODULO = 0x8000

# Connect request, byte for byte as the ATEM software sends it.
HELLO = bytes(
    [0x10, 0x14, 0x53, 0xAB, 0x00, 0x00, 0x00, 0x00, 0x00, 0x3A, 0x00, 0x00]
    + [0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]
)
# First payload byte of the switcher's answer to HELLO.
HELLO_ACCEPTED = 0x02


class ProtocolError(ValueError):
    """Malformed data from the switcher."""


@dataclass(frozen=True)
class Packet:
    """A parsed ATEM datagram."""

    flags: int
    session: int
    ack_id: int
    retransmit_from: int
    packet_id: int
    payload: bytes

    def has(self, flag: int) -> bool:
        """Return True when the given flag is set."""
        return bool(self.flags & flag)


def parse_packet(data: bytes) -> Packet:
    """Parse one datagram, or raise ProtocolError."""
    if len(data) < HEADER_LENGTH:
        raise ProtocolError(f"datagram too short ({len(data)} bytes)")
    if len(data) > MAX_PACKET_LENGTH:
        raise ProtocolError(f"datagram too long ({len(data)} bytes)")
    word0, session, ack_id, retransmit_from, _unused, packet_id = struct.unpack_from(
        ">HHHHHH", data, 0
    )
    length = word0 & MAX_PACKET_LENGTH
    if length != len(data):
        raise ProtocolError(f"length field {length} does not match datagram ({len(data)})")
    return Packet(
        flags=word0 >> 11,
        session=session,
        ack_id=ack_id,
        retransmit_from=retransmit_from,
        packet_id=packet_id,
        payload=bytes(data[HEADER_LENGTH:]),
    )


def build_packet(
    flags: int,
    session: int,
    *,
    packet_id: int = 0,
    ack_id: int = 0,
    payload: bytes = b"",
) -> bytes:
    """Build one datagram."""
    length = HEADER_LENGTH + len(payload)
    if length > MAX_PACKET_LENGTH:
        raise ValueError(f"packet too long ({length} bytes)")
    header = struct.pack(
        ">HHHHHH",
        ((flags & 0x1F) << 11) | length,
        session & 0xFFFF,
        ack_id & 0xFFFF,
        0,
        0,
        packet_id & 0xFFFF,
    )
    return header + payload


def build_ack(session: int, ack_id: int) -> bytes:
    """Acknowledge every switcher packet up to and including ack_id."""
    return build_packet(FLAG_ACK_REPLY, session, ack_id=ack_id)


def mark_retransmit(packet: bytes) -> bytes:
    """Return a copy of a packet we sent before with the retransmit flag set."""
    raw = bytearray(packet)
    raw[0] |= FLAG_RETRANSMIT << 3
    return bytes(raw)


def split_commands(payload: bytes) -> list[tuple[str, bytes]]:
    """Split a payload into (name, data) tuples, or raise ProtocolError."""
    commands: list[tuple[str, bytes]] = []
    offset = 0
    while offset < len(payload):
        if len(payload) - offset < COMMAND_HEADER_LENGTH:
            raise ProtocolError(f"{len(payload) - offset} trailing bytes")
        length = struct.unpack_from(">H", payload, offset)[0]
        if length < COMMAND_HEADER_LENGTH or offset + length > len(payload):
            raise ProtocolError(f"bad command length {length} at offset {offset}")
        raw_name = payload[offset + 4 : offset + 8]
        if not all(0x20 <= char < 0x7F for char in raw_name):
            raise ProtocolError(f"bad command name {raw_name!r}")
        commands.append((raw_name.decode("ascii"), payload[offset + 8 : offset + length]))
        offset += length
    return commands


def build_command(name: str, data: bytes) -> bytes:
    """Build one command for a payload."""
    raw_name = name.encode("ascii")
    if len(raw_name) != 4:
        raise ValueError(f"command name must be 4 characters: {name!r}")
    return struct.pack(">HH", COMMAND_HEADER_LENGTH + len(data), 0) + raw_name + data


def pack_payloads(commands: list[bytes]) -> list[bytes]:
    """Group commands into payloads of at most MAX_PAYLOAD bytes."""
    payloads: list[bytes] = []
    current = b""
    for command in commands:
        if len(command) > MAX_PAYLOAD:
            raise ValueError(f"command too long ({len(command)} bytes)")
        if current and len(current) + len(command) > MAX_PAYLOAD:
            payloads.append(current)
            current = b""
        current += command
    if current:
        payloads.append(current)
    return payloads

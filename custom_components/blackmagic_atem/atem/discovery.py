"""Ask a switcher for its stable unique id (DNS-SD over unicast).

ATEMs advertise themselves with mDNS: newer models (ATEM Mini family) as
_switcher_ctrl._udp, older ones as _blackmagic._tcp with class=AtemSwitcher.
Both carry a "unique id" TXT entry that survives IP address changes.

Home Assistant's zeroconf discovery hands us those records directly. When a
switcher is added by hand, this module asks the switcher itself: a standard
DNS query sent straight to its mDNS port (a "legacy unicast" query, RFC 6762
section 6.7), which the switcher answers directly. Nothing is multicast and
only the configured host is contacted.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import struct
from typing import Any

from .state import clean_text, normalize_unique_id

MDNS_PORT = 5353
SERVICE_SWITCHER_CTRL = "_switcher_ctrl._udp.local"
SERVICE_BLACKMAGIC = "_blackmagic._tcp.local"
ATEM_CLASS = "atemswitcher"

_TYPE_PTR = 12
_TYPE_TXT = 16
_MAX_RESPONSES = 32
_MAX_JUMPS = 32


@dataclass(frozen=True)
class AtemServiceInfo:
    """What the switcher's own service record says."""

    unique_id: str
    name: str | None


def is_atem_service(service_type: str, properties: dict[str, Any]) -> bool:
    """Return True when a discovered service belongs to an ATEM switcher."""
    service = service_type.rstrip(".").lower()
    if service == SERVICE_SWITCHER_CTRL:
        return True
    if service == SERVICE_BLACKMAGIC:
        return str(properties.get("class", "")).strip().lower() == ATEM_CLASS
    return False


def unique_id_from_properties(properties: dict[str, Any]) -> str | None:
    """Return the normalized unique id from mDNS TXT properties."""
    value = properties.get("unique id")
    return normalize_unique_id(str(value)) if value is not None else None


# ---------------------------------------------------------------------------
# Minimal DNS message handling (bounded, defensive)
# ---------------------------------------------------------------------------


def _encode_name(name: str) -> bytes:
    out = b""
    for label in name.rstrip(".").split("."):
        raw = label.encode("utf-8")
        if not 0 < len(raw) < 64:
            raise ValueError(f"bad DNS label in {name!r}")
        out += bytes([len(raw)]) + raw
    return out + b"\0"


def build_query(query_id: int, questions: list[tuple[str, int]]) -> bytes:
    """Build a DNS query (class IN) for the given (name, type) questions."""
    message = struct.pack(">HHHHHH", query_id, 0, len(questions), 0, 0, 0)
    for name, record_type in questions:
        message += _encode_name(name) + struct.pack(">HH", record_type, 1)
    return message


def _read_name(message: bytes, offset: int) -> tuple[str, int]:
    labels: list[str] = []
    jumps = 0
    end: int | None = None
    while True:
        if offset >= len(message):
            raise ValueError("name runs past the message")
        length = message[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(message):
                raise ValueError("truncated name pointer")
            if end is None:
                end = offset + 2
            jumps += 1
            if jumps > _MAX_JUMPS:
                raise ValueError("name pointer loop")
            offset = ((length & 0x3F) << 8) | message[offset + 1]
            continue
        labels.append(message[offset + 1 : offset + 1 + length].decode("utf-8", "replace"))
        offset += 1 + length
    return ".".join(labels), (end if end is not None else offset)


def parse_records(message: bytes) -> list[tuple[str, int, Any]]:
    """Return (name, type, data) for the PTR and TXT records in a DNS message."""
    if len(message) < 12:
        raise ValueError("DNS message too short")
    questions, answers, authority, additional = struct.unpack_from(">HHHH", message, 4)
    offset = 12
    for _ in range(questions):
        _name, offset = _read_name(message, offset)
        offset += 4
    records: list[tuple[str, int, Any]] = []
    for _ in range(min(answers + authority + additional, 256)):
        name, offset = _read_name(message, offset)
        if offset + 10 > len(message):
            raise ValueError("truncated record")
        record_type, _cls, _ttl, length = struct.unpack_from(">HHIH", message, offset)
        offset += 10
        data = message[offset : offset + length]
        if len(data) != length:
            raise ValueError("truncated record data")
        if record_type == _TYPE_PTR:
            records.append((name.lower(), record_type, _read_name(message, offset)[0]))
        elif record_type == _TYPE_TXT:
            items: dict[str, str] = {}
            position = 0
            while position < len(data):
                item_length = data[position]
                item = data[position + 1 : position + 1 + item_length]
                key, _sep, value = item.partition(b"=")
                items[clean_text(key).lower()] = clean_text(value, 255)
                position += 1 + item_length
            records.append((name.lower(), record_type, items))
        offset += length
    return records


class _Collector(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.messages: list[bytes] = []
        self.event = asyncio.Event()

    def datagram_received(self, data: bytes, addr: Any) -> None:
        if len(self.messages) < _MAX_RESPONSES:
            self.messages.append(data)
            self.event.set()


async def _ask(
    transport: asyncio.DatagramTransport,
    collector: _Collector,
    query_id: int,
    questions: list[tuple[str, int]],
    answer_time: float,
) -> list[tuple[str, int, Any]]:
    collector.messages.clear()
    collector.event.clear()
    transport.sendto(build_query(query_id, questions))
    waiter = asyncio.ensure_future(collector.event.wait())
    await asyncio.wait({waiter}, timeout=answer_time)
    if not waiter.done():
        waiter.cancel()
        return []
    # A short grace period for answers split over more datagrams.
    await asyncio.sleep(0.15)
    records: list[tuple[str, int, Any]] = []
    for message in collector.messages:
        try:
            if struct.unpack_from(">H", message, 0)[0] != query_id:
                continue
            records.extend(parse_records(message))
        except (ValueError, struct.error, IndexError):
            continue
    return records


async def async_query_service_info(
    host: str, port: int = MDNS_PORT, answer_time: float = 1.5
) -> AtemServiceInfo | None:
    """Ask the switcher at host for its ATEM service record; None if it does not answer."""
    loop = asyncio.get_running_loop()
    try:
        transport, collector = await loop.create_datagram_endpoint(
            _Collector, remote_addr=(host, port)
        )
    except OSError:
        return None
    try:
        services = (SERVICE_SWITCHER_CTRL, SERVICE_BLACKMAGIC)
        records = await _ask(
            transport, collector, 0x4154, [(s, _TYPE_PTR) for s in services], answer_time
        )
        instances = [
            (service, data)
            for name, record_type, data in records
            for service in services
            if record_type == _TYPE_PTR and name == service
        ]
        texts = {name: data for name, record_type, data in records if record_type == _TYPE_TXT}
        for query_id, (_service, instance) in enumerate(instances, start=0x4155):
            if instance.lower() not in texts:
                for name, record_type, data in await _ask(
                    transport, collector, query_id, [(instance, _TYPE_TXT)], answer_time
                ):
                    if record_type == _TYPE_TXT:
                        texts[name] = data
        for service, instance in instances:
            properties = texts.get(instance.lower(), {})
            if not is_atem_service(service, properties):
                continue
            unique_id = unique_id_from_properties(properties)
            if unique_id:
                return AtemServiceInfo(unique_id=unique_id, name=properties.get("name") or None)
        return None
    finally:
        transport.close()

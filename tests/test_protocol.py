"""Tests for packet framing, commands and the state decoder."""

from __future__ import annotations

import struct

import pytest

from custom_components.blackmagic_atem.atem import AtemState, commands, normalize_unique_id
from custom_components.blackmagic_atem.atem.packets import (
    FLAG_ACK_REQUEST,
    FLAG_RETRANSMIT,
    HELLO,
    MAX_PAYLOAD,
    ProtocolError,
    build_ack,
    build_command,
    build_packet,
    mark_retransmit,
    pack_payloads,
    parse_packet,
    split_commands,
)
from custom_components.blackmagic_atem.atem.state import (
    MAX_SOURCES,
    PORT_AUX,
    PORT_COLOR_GENERATOR,
    PORT_EXTERNAL_DIRECT,
    PORT_MASK,
    PORT_MEDIA_PLAYER_KEY,
    clean_text,
    internal_type_from_id,
)
from custom_components.blackmagic_atem.capabilities import Capabilities

from .conftest import state_from_capture

# -- packets -----------------------------------------------------------------


def test_packet_roundtrip() -> None:
    """A packet we build parses back to the same fields."""
    payload = build_command("CPvI", bytes([0, 0, 0, 1]))
    raw = build_packet(FLAG_ACK_REQUEST, 0x8001, packet_id=7, payload=payload)
    packet = parse_packet(raw)
    assert packet.has(FLAG_ACK_REQUEST)
    assert (packet.session, packet.packet_id) == (0x8001, 7)
    assert split_commands(packet.payload) == [("CPvI", bytes([0, 0, 0, 1]))]
    assert parse_packet(mark_retransmit(raw)).has(FLAG_RETRANSMIT)
    assert parse_packet(build_ack(5, 9)).ack_id == 9
    assert parse_packet(HELLO).payload[0] == 1


@pytest.mark.parametrize(
    "data",
    [
        b"\x00" * 11,
        b"\x00" * 2048,
        build_packet(FLAG_ACK_REQUEST, 1, payload=b"abcd")[:-1],
    ],
)
def test_bad_packets(data: bytes) -> None:
    """Too short, too long and wrong length fields are refused."""
    with pytest.raises(ProtocolError):
        parse_packet(data)


@pytest.mark.parametrize(
    "payload",
    [
        b"\x00\x08\x00",  # trailing bytes
        b"\x00\x04\x00\x00ABCD",  # length below header size
        b"\x00\x20\x00\x00ABCD",  # longer than the payload
        b"\x00\x08\x00\x00AB\x01D",  # control character in the name
    ],
)
def test_bad_commands(payload: bytes) -> None:
    """Malformed command lists raise ProtocolError."""
    with pytest.raises(ProtocolError):
        split_commands(payload)


def test_build_limits() -> None:
    """Names must be 4 characters, packets and commands must fit."""
    with pytest.raises(ValueError):
        build_command("ABC", b"")
    with pytest.raises(ValueError):
        build_packet(0, 0, payload=b"\x00" * 2100)
    with pytest.raises(ValueError):
        pack_payloads([b"\x00" * (MAX_PAYLOAD + 1)])
    chunks = pack_payloads([b"\x00" * 800, b"\x00" * 800, b"\x00" * 10])
    assert [len(c) for c in chunks] == [800, 810]


# -- commands ----------------------------------------------------------------


def test_commands_encode() -> None:
    """Command bytes match what the switchers accepted in our tests."""
    assert commands.program_input(1, 1000) == build_command("CPgI", bytes([1, 0, 0x03, 0xE8]))
    assert commands.preview_input(0, 2) == build_command("CPvI", bytes([0, 0, 0, 2]))
    assert commands.cut(0) == build_command("DCut", bytes(4))
    assert commands.auto_transition(1) == build_command("DAut", bytes([1, 0, 0, 0]))
    assert commands.fade_to_black(0) == build_command("FtbA", bytes(4))
    assert commands.aux_source(2, 10010) == build_command("CAuS", bytes([1, 2, 0x27, 0x1A]))
    assert commands.keyer_on_air(0, 3, True) == build_command("CKOn", bytes([0, 3, 1, 0]))
    assert commands.dsk_on_air(1, False) == build_command("CDsL", bytes([1, 0, 0, 0]))
    assert commands.macro_run(5) == build_command("MAct", bytes([0, 5, 0, 0]))
    assert commands.macro_stop() == build_command("MAct", bytes([0xFF, 0xFF, 1, 0]))
    assert commands.multiview_source(0, 3, 1) == build_command("CMvI", bytes([0, 3, 0, 1]))


@pytest.mark.parametrize(
    "call",
    [
        lambda: commands.program_input(8, 1),
        lambda: commands.preview_input(0, 70000),
        lambda: commands.aux_source(-1, 1),
        lambda: commands.keyer_on_air(0, 99, True),
        lambda: commands.macro_run(True),
    ],
)
def test_commands_validate(call) -> None:
    """Out-of-range values never reach the wire."""
    with pytest.raises(ValueError):
        call()


# -- state from real captures --------------------------------------------------


def test_state_mini_extreme() -> None:
    """ATEM Mini Extreme (protocol 2.32, Fairlight)."""
    state = state_from_capture("mini_extreme")
    assert state.init_complete
    assert state.protocol_version == (2, 32)
    assert state.product_name == "ATEM Mini Extreme"
    assert state.model_id == 0x10
    assert state.unique_id == "0123456789abcdef0123456789abcdef"
    assert state.topology.mix_effects == 1
    assert state.topology.aux_outputs == 3
    assert state.me_keyers == {0: 4}
    assert len(state.sources) == 29
    assert state.audio_mixer == "fairlight"
    assert state.multiview_windows == 16
    assert state.aux_output_ids() == [8001, 8002, 8200]
    aux = [{s.source_id for s in state.sources_for_aux(i)} for i in range(3)]
    assert 11001 in aux[0] and 11002 not in aux[0]
    assert 11002 in aux[1] and 11001 not in aux[1]
    assert 11001 not in aux[2] and 11002 not in aux[2]
    assert state.streaming == (1, 514)
    assert state.recording == (0, 0)
    assert [m.index for m in state.macros_in_use()] == [0, 1, 2, 95]


def test_state_production_studio() -> None:
    """ATEM 2 M/E Production Studio 4K (protocol 2.30, classic audio)."""
    state = state_from_capture("production_studio_4k")
    assert state.protocol_version == (2, 30)
    assert state.unique_id is None
    assert state.topology.mix_effects == 2
    assert state.topology.multiviewers == 2
    assert state.me_keyers == {0: 2, 1: 2}
    assert state.audio_mixer == "classic"
    assert state.power == 2
    assert state.keyer_on_air[(0, 1)] is True
    assert state.dsk_on_air[0] is True
    assert state.transition_selection == {0: 1, 1: 2}
    assert len(state.sources_for_aux(0)) == 41
    assert state.streaming is None
    caps = Capabilities.from_state(state)
    assert caps.power_supplies == 2
    assert caps.multiviewers == 2
    assert caps.multiview_windows == 10
    assert Capabilities.from_dict(caps.to_dict()) == caps


def test_state_ignores_out_of_range() -> None:
    """Indexes beyond the reported topology do not grow the state."""
    state = state_from_capture("mini_extreme")
    assert state.apply("PrgI", bytes([5, 0, 0, 1])) == set()
    assert state.apply("AuxS", bytes([9, 0, 0, 1])) == set()
    assert state.apply("KeOn", bytes([0, 9, 1, 0])) == set()
    assert state.apply("DskS", bytes([4, 1, 0, 0])) == set()
    assert state.apply("MvIn", bytes([3, 0, 0, 1])) == set()
    assert state.apply("MPrp", struct.pack(">HBBHH", 500, 1, 0, 0, 0)) == set()
    assert state.apply("TrPs", bytes([7, 1])) == set()
    assert state.apply("TrSS", bytes([7, 0, 1])) == set()
    assert state.apply("FtbS", bytes([7, 1, 0])) == set()
    assert state.apply("_MeC", bytes([20, 4])) == set()
    assert state.apply("Xxxx", b"") == set()


def test_state_reports_only_real_changes() -> None:
    """Repeating a value gives no change; a new one does."""
    state = state_from_capture("mini_extreme")
    assert state.apply("PrgI", bytes([0, 0, 0, 1])) == set()
    assert state.apply("PrgI", bytes([0, 0, 0, 2])) == {("program", 0)}
    for name, data in (
        ("_ver", bytes([0, 2, 0, 32])),
        ("_MAC", bytes([100])),
        ("_mpl", bytes([20, 0])),
    ):
        assert state.apply(name, data) == set()
    assert state.apply("Warn", b"DVE unavailable\0") == {("message",)}
    assert state.apply("Warn", b"DVE unavailable\0") == {("message",)}
    assert state.message_count == 2
    assert state.apply("InCm", b"\x01") == set()
    assert state.apply("MRPr", bytes([1, 0, 0, 2])) == {("macro_run",)}
    assert state.macro_running == 2


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("_ver", b"\x00"),
        ("_pin", b"short"),
        ("WhoI", b"abc"),
        ("_top", b"\x01\x02"),
        ("InPr", b"\x00\x01"),
        ("PrgI", b"\x00"),
        ("MPrp", b"\x00"),
        ("StRS", b"\x00"),
        ("Powr", b""),
    ],
)
def test_state_rejects_short_data(name: str, data: bytes) -> None:
    """Too-short commands raise ProtocolError (the client counts and skips them)."""
    with pytest.raises(ProtocolError):
        AtemState().apply(name, data)


def test_state_caps_sources() -> None:
    """A device flooding InPr cannot grow the source list without bound."""
    state = AtemState()
    for source_id in range(MAX_SOURCES + 50):
        state.apply("InPr", struct.pack(">H", source_id) + b"x" * 24)
    assert len(state.sources) == MAX_SOURCES


def test_old_protocol_layouts() -> None:
    """Pre-2.30 topology and pre-2.28 sources (availability unknown)."""
    state = AtemState()
    state.apply("_ver", bytes([0, 2, 0, 22]))
    state.apply("_top", bytes([1, 20, 1, 1, 0, 2, 0, 4, 1, 1, 1, 0, 0]))
    assert state.topology.multiviewers is None
    assert state.topology.serial_ports == 0
    assert state.topology.max_hyperdecks == 4
    state.apply("InPr", struct.pack(">H", 3) + b"Camera 3".ljust(20, b"\0") + b"CAM3")
    state.apply("InPr", struct.pack(">H", 8001) + b"Aux".ljust(20, b"\0") + b"AUX1")
    assert [s.source_id for s in state.sources_for_me(0)] == [3]
    assert [s.source_id for s in state.sources_for_aux(0)] == [3]
    assert len(state.sources_for_multiview()) == 2


def test_helpers() -> None:
    """Text cleaning, id fallbacks and unique ids."""
    assert clean_text(b"  Cam\x07 1\x00garbage") == "Cam 1"
    assert clean_text(b"x" * 100) == "x" * 64
    assert internal_type_from_id(2001) == PORT_COLOR_GENERATOR
    assert internal_type_from_id(3011) == PORT_MEDIA_PLAYER_KEY
    assert internal_type_from_id(4010) == PORT_MASK
    assert internal_type_from_id(8003) == PORT_AUX
    assert internal_type_from_id(11002) == PORT_EXTERNAL_DIRECT
    assert normalize_unique_id(" 7C2E0D080C80 ") == "7c2e0d080c80"
    assert normalize_unique_id("not-hex!") is None
    assert normalize_unique_id(None) is None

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
    assert state.streaming == 1
    assert state.recording == 0
    assert state.recording_time_available is None
    assert len(state.fairlight_sources) == 11
    assert state.stills == {0: "Still 1", 1: "Still 2", 2: "Still 3", 3: "Still 4"}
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


def test_status_flags() -> None:
    """Streaming and recording flag words."""
    from custom_components.blackmagic_atem.atem import (
        recording_error,
        recording_state,
        streaming_error,
        streaming_state,
    )

    assert streaming_state(0x01) == "idle"
    assert streaming_state(0x02) == "connecting"
    assert streaming_state(0x04) == "streaming"
    assert streaming_state(0x24) == "stopping"
    assert streaming_error(0x01) is None
    assert streaming_error(0x11) == "invalid_state"
    assert streaming_error(0x8001) == "unknown"
    assert recording_state(0x00) == "idle"
    assert recording_state(0x03) == "recording"
    assert recording_state(0x81) == "stopping"
    assert recording_error(0x00) == "no_media"
    assert recording_error(0x02) == "none"
    assert recording_error(0x10) == "media_unformatted"
    assert recording_error(0x04) == "media_full"
    assert recording_error(0x08) == "media_error"
    assert recording_error(0x22) == "dropping_frames"
    assert recording_error(0x8000) == "unknown"


def test_new_decoders_and_caps() -> None:
    """Disks, audio and media pool updates; caps and deletes."""
    state = state_from_capture("mini_extreme")
    disk = struct.pack(">II", 1, 60) + struct.pack(">H", 4) + b"SSD".ljust(64, b"\0")
    assert state.apply("RTMD", disk) == {("recording",)}
    assert state.apply("RTMD", disk) == set()
    assert state.apply("RTMD", struct.pack(">II", 1, 0) + struct.pack(">H", 0x20)) == {
        ("recording",)
    }
    assert state.apply("RTMD", struct.pack(">II", 1, 0) + struct.pack(">H", 0x20)) == set()
    for disk_id in range(20):
        state.apply("RTMD", struct.pack(">II", disk_id, 0) + struct.pack(">H", 1))
    assert len(state.recording_disks) == 8
    assert state.apply("RTMS", struct.pack(">HHI", 2, 0, 600)) == {("recording",)}
    assert state.recording_time_available == 600
    assert state.apply("FASD", struct.pack(">H", 1) + bytes(6) + struct.pack(">q", -256)) == {
        ("audio_inputs",)
    }
    assert state.apply("FASD", struct.pack(">H", 1) + bytes(6) + struct.pack(">q", -256)) == set()
    assert state.apply("MPfe", bytes([0, 0, 0, 1, 0]) + bytes(19)) == {("media_pool",)}
    assert state.apply("MPfe", bytes([0, 0, 0, 1, 0]) + bytes(19)) == set()
    assert state.apply("MPfe", bytes([1, 0, 0, 1, 1]) + bytes(19)) == set()
    assert state.apply("MPCS", bytes([0, 0]) + bytes(66)) == set()
    assert state.apply("MPCE", bytes([5, 1, 0, 0])) == set()
    assert state.apply("MPCS", bytes([20, 1]) + bytes(66)) == set()
    assert state.apply("MPfe", bytes([0, 0, 0x01, 0x00, 1]) + bytes(19)) == set()
    classic = AtemState()
    data = struct.pack(">HB", 1001, 2) + bytes(3) + struct.pack(">HB", 0x20, 1)
    assert classic.apply("AMIP", data) == {("audio_inputs",), ("audio", 1001)}
    assert classic.apply("AMIP", data) == set()
    for index in range(300):
        classic.apply("AMIP", struct.pack(">HB", index + 2000, 0) + bytes(6))
        classic.apply("FAIP", struct.pack(">HB", index, 0) + bytes(5))
    assert len(classic.classic_audio) == 256
    assert len(classic.fairlight_inputs) == 256
    many = AtemState()
    for source in range(600):
        many.apply("FASP", struct.pack(">H", 1) + bytes(6) + struct.pack(">q", source) + bytes(34))
    assert len(many.fairlight_sources) == 512


def test_new_commands() -> None:
    """Streaming, recording, audio and media player commands."""
    assert commands.streaming(True) == build_command("StrR", bytes([1, 0, 0, 0]))
    assert commands.recording(False) == build_command("RcTM", bytes(4))
    cami = commands.classic_audio_mix_option(1001, 2)
    assert cami == build_command("CAMI", bytes([1, 0, 0x03, 0xE9, 2]) + bytes(7))
    cfsp = commands.fairlight_mix_option(1, -256, 4)
    assert len(cfsp) == 8 + 48
    assert cfsp[8:12] == bytes([0x01, 0x00, 0x00, 0x01])
    assert struct.unpack_from(">q", cfsp, 16)[0] == -256
    assert cfsp[8 + 44] == 4
    assert commands.media_player_still(1, 3) == build_command(
        "MPSS", bytes([3, 1, 1, 3, 0, 0, 0, 0])
    )
    assert commands.media_player_clip(0, 1) == build_command(
        "MPSS", bytes([5, 0, 2, 0, 1, 0, 0, 0])
    )
    with pytest.raises(ValueError):
        commands.fairlight_mix_option(1, -256, 3)
    with pytest.raises(ValueError):
        commands.fairlight_mix_option(1, 2**64, 2)
    with pytest.raises(ValueError):
        commands.classic_audio_mix_option(1, 3)


# -- transition rates, stream statistics, camera control (v0.3.0) ---------------


def test_rates_stats_and_cameras_from_captures() -> None:
    """Rates, stream statistics and camera values from both captures."""
    state = state_from_capture("mini_extreme")
    assert state.transition_rates == {(0, 0): 25, (0, 1): 25, (0, 2): 25, (0, 3): 25}
    assert state.fade_to_black_rate == {0: 25}
    assert (state.stream_bitrate, state.stream_cache) == (0, 0)
    assert state.camera_ids() == list(range(1, 9))
    assert sorted(state.cameras) == list(range(1, 9))
    camera1 = state.cameras[1]
    assert camera1[(8, 0)] == (0, 0, 0, 435)
    assert camera1[(8, 2)] == (2048, 2048, 2048, 2048)
    assert camera1[(1, 2)] == (5150, 0)
    assert camera1[(1, 5)] == (20000,)
    assert camera1[(1, 13)] == (0,)
    assert camera1[(1, 8)] == (1,)
    studio = state_from_capture("production_studio_4k")
    assert studio.transition_rates[(1, 3)] == 25
    assert studio.camera_ids() == list(range(1, 21))
    assert Capabilities.from_state(studio).cameras == list(range(1, 21))


def test_camera_records_are_bounded() -> None:
    """Unknown types, too many values, bad ids and floods are ignored."""
    state = AtemState()
    head = bytes([1, 8, 0, 0x80, 0, 0, 0, 4]) + bytes(8)
    assert state.apply("CCdP", head + struct.pack(">4h", 1, 2, 3, 4)) == {("camera", 1)}
    assert state.apply("CCdP", head + struct.pack(">4h", 1, 2, 3, 4)) == set()
    assert state.apply("CCdP", head + b"\0\1") == set()  # too short for 4 values
    assert state.apply("CCdP", bytes([1, 8, 0, 5]) + bytes(20)) == set()  # string type
    assert state.apply("CCdP", bytes([0, 8, 0, 1, 0, 1]) + bytes(18)) == set()  # camera 0
    many = bytes([1, 8, 0, 0x80, 0, 0, 0, 9]) + bytes(8) + bytes(18)
    assert state.apply("CCdP", many) == set()
    for parameter in range(70):
        state.apply("CCdP", bytes([2, 9, parameter, 1, 0, 1]) + bytes(10) + b"\5" + bytes(7))
    assert len(state.cameras[2]) == 64
    with pytest.raises(ProtocolError):
        state.apply("CCdP", bytes(10))
    # A rate for an M/E the switcher does not have is ignored.
    state.topology = state_from_capture("mini_extreme").topology
    assert state.apply("TMxP", bytes([3, 30, 0, 0])) == set()
    assert state.apply("FtbP", bytes([3, 30, 0, 0])) == set()
    assert state.apply("SRSS", struct.pack(">IH", 6_000_000, 250) + bytes(2)) == {("stream_stats",)}
    assert (state.stream_bitrate, state.stream_cache) == (6_000_000, 100)
    assert state.apply("SRSS", struct.pack(">IH", 6_000_000, 250) + bytes(2)) == set()


def test_rate_and_camera_commands() -> None:
    """Bytes as the Mini Extreme and the 2 M/E Production Studio 4K accepted them."""
    assert commands.transition_rate(0, 0, 30) == build_command("CTMx", bytes([0, 30, 0, 0]))
    assert commands.transition_rate(1, 1, 30) == build_command("CTDp", bytes([1, 1, 30]) + bytes(5))
    wipe = struct.pack(">HBB", 1, 0, 30) + bytes(16)
    assert commands.transition_rate(0, 2, 30) == build_command("CTWp", wipe)
    assert commands.transition_rate(0, 3, 30) == build_command("CTDv", wipe)
    assert commands.fade_to_black_rate(1, 30) == build_command("FtbC", bytes([1, 1, 30, 0]))
    lift = bytes([1, 8, 0, 0, 0x80, 0, 0, 0, 0, 4]) + bytes(6) + struct.pack(">4h", *[100] * 4)
    assert commands.camera_control(1, 8, 0, 0x80, (100, 100, 100, 100)) == build_command(
        "CCmd", lift
    )
    gain = bytes([1, 1, 13, 0, 1, 0, 0, 1]) + bytes(8) + bytes([6]) + bytes(7)
    assert commands.camera_control(1, 1, 13, 1, (6,)) == build_command("CCmd", gain)
    shutter = bytes([1, 1, 5, 0, 3, 0, 0, 0, 0, 0, 0, 1]) + bytes(4) + struct.pack(">i", 10000)
    assert commands.camera_control(1, 1, 5, 3, (10000,)) == build_command(
        "CCmd", shutter + bytes(4)
    )
    void = bytes([2, 0, 1, 0, 0]) + bytes(11) + bytes(8)
    assert commands.camera_control(2, 0, 1, 0) == build_command("CCmd", void)


@pytest.mark.parametrize(
    "call",
    [
        lambda: commands.transition_rate(0, 4, 25),
        lambda: commands.transition_rate(0, 0, 0),
        lambda: commands.transition_rate(0, 0, 251),
        lambda: commands.fade_to_black_rate(0, 0),
        lambda: commands.camera_control(0, 0, 0, 0x80, (1,)),
        lambda: commands.camera_control(1, 300, 0, 0x80, (1,)),
        lambda: commands.camera_control(1, 0, 0, 5, (1,)),
        lambda: commands.camera_control(1, 0, 0, 1, (200,)),
        lambda: commands.camera_control(1, 0, 0, 0, (1,)),
        lambda: commands.camera_control(1, 0, 0, 1, tuple(range(9))),
    ],
)
def test_rate_and_camera_commands_validate(call) -> None:
    """Out-of-range rates and camera values never reach the wire."""
    with pytest.raises(ValueError):
        call()


def test_frame_rates() -> None:
    """Frames per second per video mode (interlaced counts frames)."""
    from custom_components.blackmagic_atem.atem import frame_rate

    assert frame_rate(9) == 24.0
    assert frame_rate(6) == 25.0
    assert frame_rate(0) == 29.97
    assert frame_rate(13) == 59.94
    assert frame_rate(None) is None
    assert frame_rate(99) is None


def test_transition_style_command() -> None:
    """CTTp with field mask 1 (style), as both switchers accepted it."""
    assert commands.transition_style(1, 2) == build_command("CTTp", bytes([1, 1, 2, 0]))
    with pytest.raises(ValueError):
        commands.transition_style(0, 5)


def test_audio_controls_from_captures() -> None:
    """Fairlight fader, gain, balance, EQ, delay and dynamics; classic gain and balance."""
    state = state_from_capture("mini_extreme")
    left = state.fairlight_sources[(1, -256)]
    assert (left.fader, left.gain, left.balance, left.eq_enabled, left.max_delay) == (
        0,
        0,
        0,
        True,
        0,
    )
    right = state.fairlight_sources[(1, -255)]
    assert (right.fader, right.gain, right.balance) == (-480, 66, -1150)
    # Delay: only the microphone inputs (1301, 1302) have it, up to 8 frames.
    assert state.fairlight_sources[(2, -65280)].max_delay == 0
    mic = state.fairlight_sources[(1301, -65280)]
    assert (mic.source_type, mic.max_delay, mic.delay) == (1, 8, 0)
    expander = state.fairlight_dynamics[(1, -256)]["expander"]
    assert (expander["enabled"], expander["threshold"], expander["range"]) == (False, -4500, 1800)
    assert (expander["ratio"], expander["attack"], expander["release"]) == (110, 140, 9300)
    dynamics = state.fairlight_dynamics[(1, -256)]
    assert dynamics["compressor"] == {
        "enabled": True,
        "threshold": -3500,
        "ratio": 200,
        "attack": 140,
        "hold": 0,
        "release": 9300,
    }
    assert dynamics["limiter"]["threshold"] == -1200
    assert dynamics["limiter"]["attack"] == 71
    assert (left.eq_gain, left.makeup_gain) == (0, 0)
    # Tally: input 1 on program and preview; audio tally of input 1 (both sides).
    assert state.tally[1] == 3
    assert state.fairlight_audio_tally[(1, -256)] is True
    assert state.fairlight_audio_tally[(2, -65280)] is False
    studio_tally = state_from_capture("production_studio_4k")
    assert studio_tally.tally[3] == 3
    assert studio_tally.classic_audio_tally[3] is True
    assert studio_tally.classic_audio_tally[2] is False
    assert state.stream_duration == 0
    studio = state_from_capture("production_studio_4k")
    assert (studio.classic_audio[2].gain, studio.classic_audio[2].balance) == (15327, -900)
    assert state.apply("SRST", bytes([1, 2, 3, 0, 0])) == {("stream_duration",)}
    assert state.stream_duration == 3723


def test_audio_commands() -> None:
    """Bytes as the Mini Extreme and the 2 M/E Production Studio 4K accepted them."""
    delay = bytearray(48)
    struct.pack_into(">HH", delay, 0, 0x01, 1301)
    struct.pack_into(">q", delay, 8, -65280)
    delay[16] = 4
    assert commands.fairlight_source(1301, -65280, delay=4) == build_command("CFSP", bytes(delay))
    expander = bytearray(40)
    expander[0] = 1
    struct.pack_into(">H", expander, 2, 1)
    struct.pack_into(">q", expander, 8, -256)
    expander[16] = 1
    assert commands.fairlight_expander(1, -256, enabled=True) == build_command(
        "CIXP", bytes(expander)
    )
    data = bytearray(48)
    struct.pack_into(">HH", data, 0, 0x80, 1)
    struct.pack_into(">q", data, 8, -256)
    struct.pack_into(">i", data, 40, -1000)
    assert commands.fairlight_source(1, -256, fader=-1000) == build_command("CFSP", bytes(data))
    combined = commands.fairlight_source(2, -65280, gain=-300, balance=2000, eq=False, delay=1)
    assert struct.unpack_from(">H", combined, 8)[0] == 0x01 | 0x02 | 0x08 | 0x40
    compressor = bytearray(40)
    compressor[0] = 1
    struct.pack_into(">H", compressor, 2, 1)
    struct.pack_into(">q", compressor, 8, -256)
    compressor[16] = 1
    assert commands.fairlight_compressor(1, -256, enabled=True) == build_command(
        "CICP", bytes(compressor)
    )
    full = commands.fairlight_compressor(
        1, -256, enabled=False, threshold=-2000, ratio=400, attack=500, hold=0, release=10000
    )
    assert full[8] == 0x3F
    assert struct.unpack_from(">ih2xiii", full, 8 + 20) == (-2000, 400, 500, 0, 10000)
    limiter = commands.fairlight_limiter(1, -256, threshold=-600, release=5000)
    assert len(limiter) == 8 + 36
    assert limiter[8] == 0x02 | 0x10
    assert struct.unpack_from(">iiii", limiter, 8 + 20) == (-600, 0, 0, 5000)
    eq = commands.fairlight_source(1, -256, eq_gain=-300, makeup_gain=600)
    assert struct.unpack_from(">H", eq, 8)[0] == 0x10 | 0x20
    assert struct.unpack_from(">ii", eq, 8 + 28) == (-300, 600)
    cami = bytes([2, 0, 0, 1, 0, 0, 0x40, 0, 0, 0, 0, 0])
    assert commands.classic_audio(1, gain=16384) == build_command("CAMI", cami)
    cami = bytes([4, 0, 0, 1, 0, 0, 0, 0, 0x07, 0xD0, 0, 0])
    assert commands.classic_audio(1, balance=2000) == build_command("CAMI", cami)


@pytest.mark.parametrize(
    "call",
    [
        lambda: commands.fairlight_source(1, -256),
        lambda: commands.fairlight_source(1, -256, fader=1001),
        lambda: commands.fairlight_source(1, -256, gain=-10001),
        lambda: commands.fairlight_source(1, -256, balance=10001),
        lambda: commands.fairlight_source(1, 2**63, eq=True),
        lambda: commands.fairlight_compressor(1, -256),
        lambda: commands.fairlight_compressor(1, -256, ratio=50),
        lambda: commands.fairlight_limiter(1, -256),
        lambda: commands.fairlight_limiter(1, -256, threshold=10),
        lambda: commands.fairlight_source(1, -256, makeup_gain=-1),
        lambda: commands.classic_audio(1),
        lambda: commands.classic_audio(1, gain=70000),
    ],
)
def test_audio_commands_validate(call) -> None:
    """Out-of-range audio values never reach the wire."""
    with pytest.raises(ValueError):
        call()


def test_tally_records_are_bounded() -> None:
    """Short or oversized tally records are handled without errors."""
    state = AtemState()
    assert state.apply("TlSr", struct.pack(">H", 500) + bytes([0, 1, 1])) == {("tally",)}
    assert state.tally == {1: 1}
    assert state.apply("TlSr", struct.pack(">H", 500) + bytes([0, 1, 1])) == set()
    assert state.apply("AMTl", struct.pack(">H", 2) + bytes([0, 1, 1, 0, 2, 0])) == {
        ("audio_tally",)
    }
    assert state.classic_audio_tally == {1: True, 2: False}
    assert state.apply("AMTl", struct.pack(">H", 2) + bytes([0, 1, 1, 0, 2, 0])) == set()
    record = struct.pack(">H", 9) + bytes(6) + struct.pack(">qHB", -256, 1, 1)
    assert state.apply("FMTl", record) == {("audio_tally",)}
    assert state.fairlight_audio_tally == {(1, -256): True}
    assert state.apply("FMTl", record) == set()
    with pytest.raises(ProtocolError):
        state.apply("TlSr", b"")

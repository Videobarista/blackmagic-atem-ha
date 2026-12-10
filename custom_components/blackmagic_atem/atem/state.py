"""Switcher state, built from the commands an ATEM sends.

Layouts come from public protocol knowledge and were checked against
captures of an ATEM Mini Extreme (protocol 2.32) and an ATEM 2 M/E
Production Studio 4K (protocol 2.30). Padding bytes are not zeroed by the
switcher, so only documented bytes are ever read.

Everything a switcher sends is untrusted: lengths are checked, indexes are
validated against the reported topology and hard caps, and texts are
cleaned and length-limited, so a broken or fake device cannot make the
state grow without bound.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import struct
import unicodedata

from .packets import ProtocolError

# Hard caps, well above the biggest Constellation.
MAX_MIX_EFFECTS = 8
MAX_KEYERS = 16
MAX_DSKS = 8
MAX_AUX = 128
MAX_SOURCES = 1024
MAX_MACROS = 1024
MAX_MULTIVIEWERS = 16
MAX_MULTIVIEW_WINDOWS = 64
MAX_AUDIO_INPUTS = 256
MAX_AUDIO_SOURCES = 512
MAX_DISKS = 8
MAX_STILLS = 256
MAX_CLIPS = 16
MAX_CAMERAS = 255
MAX_CAMERA_PARAMETERS = 64
MAX_CAMERA_VALUES = 8
MAX_NAME_LENGTH = 64
MAX_MESSAGE_LENGTH = 255

# Source availability bits (InPr).
AVAIL_AUX = 0x01
AVAIL_MULTIVIEWER = 0x02
AVAIL_SUPERSOURCE_ART = 0x04
AVAIL_SUPERSOURCE_BOX = 0x08
AVAIL_KEY_SOURCE = 0x10
AVAIL_AUX1 = 0x20
AVAIL_AUX2 = 0x40
AVAIL_WEBCAM_OUT = 0x80
AVAIL_ANY_AUX = AVAIL_AUX | AVAIL_AUX1 | AVAIL_AUX2 | AVAIL_WEBCAM_OUT

# Internal port types (InPr).
PORT_EXTERNAL = 0
PORT_BLACK = 1
PORT_COLOR_BARS = 2
PORT_COLOR_GENERATOR = 3
PORT_MEDIA_PLAYER_FILL = 4
PORT_MEDIA_PLAYER_KEY = 5
PORT_SUPERSOURCE = 6
PORT_EXTERNAL_DIRECT = 7
PORT_ME_OUTPUT = 128
PORT_AUX = 129
PORT_MASK = 130
PORT_MULTIVIEWER = 131
PORT_AUDIO_MONITOR = 132

# Source ids of the aux outputs that have their own availability bit.
_SPECIFIC_AUX_BITS = {8001: AVAIL_AUX1, 8002: AVAIL_AUX2, 8200: AVAIL_WEBCAM_OUT}

ChangeKey = tuple


def clean_text(raw: bytes, limit: int = MAX_NAME_LENGTH) -> str:
    """Decode a device text: stop at NUL, drop control characters, collapse spaces."""
    text = raw.split(b"\0", 1)[0].decode("utf-8", "replace")
    text = "".join(" " if unicodedata.category(ch)[0] == "C" else ch for ch in text)
    return " ".join(text.split())[:limit]


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _need(data: bytes, length: int, name: str) -> None:
    if len(data) < length:
        raise ProtocolError(f"{name}: {len(data)} bytes, need {length}")


def internal_type_from_id(source_id: int) -> int:
    """Best guess of the port type from the source id (pre-2.28 firmware)."""
    if source_id == 0:
        return PORT_BLACK
    if source_id < 1000:
        return PORT_EXTERNAL
    if source_id == 1000:
        return PORT_COLOR_BARS
    if 2000 < source_id < 3000:
        return PORT_COLOR_GENERATOR
    if 3000 <= source_id < 4000:
        return PORT_MEDIA_PLAYER_KEY if source_id % 10 else PORT_MEDIA_PLAYER_FILL
    if 4000 <= source_id < 6000:
        return PORT_MASK
    if 6000 <= source_id < 7000:
        return PORT_SUPERSOURCE
    if 8000 <= source_id < 9000:
        return PORT_AUX
    if 9000 <= source_id < 10000:
        return PORT_MULTIVIEWER
    if 11000 <= source_id < 12000:
        return PORT_EXTERNAL_DIRECT
    return PORT_ME_OUTPUT


@dataclass
class Topology:
    """What the switcher reports about its size (_top)."""

    mix_effects: int
    sources: int
    downstream_keyers: int
    aux_outputs: int
    mix_minus_outputs: int
    media_players: int
    multiviewers: int | None
    serial_ports: int
    max_hyperdecks: int
    dves: int
    stingers: int
    super_sources: int
    talkback_channels: int | None
    camera_control: bool | None


@dataclass
class Source:
    """One video source (InPr)."""

    source_id: int
    long_name: str
    short_name: str
    internal_type: int
    port_type: int | None = None
    availability: int | None = None
    me_availability: int | None = None

    @property
    def label(self) -> str:
        """Name to show: the long name, else the short name, else the id."""
        return self.long_name or self.short_name or f"Source {self.source_id}"


@dataclass
class Macro:
    """One macro slot (MPrp)."""

    index: int
    name: str
    description: str
    used: bool


@dataclass
class AudioInput:
    """A classic audio mixer input (AMIP) or a Fairlight input (FAIP)."""

    index: int
    source_type: int
    port_type: int
    mix_option: int | None = None
    # Classic audio only: fader gain (raw, 32768 = 0 dB) and balance (-10000..10000).
    gain: int | None = None
    balance: int | None = None


@dataclass
class FairlightSource:
    """One source of a Fairlight input (FASP): mono, stereo or one side of dual mono."""

    index: int
    source: int
    supported_mix_options: int
    mix_option: int
    source_type: int = 0
    max_delay: int = 0  # frames; 0 = this source has no delay
    delay: int = 0
    gain: int = 0  # input gain, dB * 100
    eq_enabled: bool = False
    balance: int = 0  # -10000 (left) .. 10000 (right)
    fader: int = 0  # dB * 100
    eq_gain: int = 0  # dB * 100
    makeup_gain: int = 0  # dB * 100


@dataclass
class RecordingDisk:
    """A recording disk (RTMD)."""

    disk_id: int
    status: int
    name: str
    time_available: int


@dataclass
class AtemState:
    """Everything we know about the switcher."""

    protocol_version: tuple[int, int] | None = None
    product_name: str | None = None
    model_id: int | None = None
    unique_id: str | None = None
    topology: Topology | None = None
    me_keyers: dict[int, int] = field(default_factory=dict)
    media_pool: tuple[int, int] | None = None
    macro_slots: int | None = None
    multiview_windows: int | None = None
    audio_mixer: str | None = None
    sources: dict[int, Source] = field(default_factory=dict)
    program: dict[int, int] = field(default_factory=dict)
    preview: dict[int, int] = field(default_factory=dict)
    in_transition: dict[int, bool] = field(default_factory=dict)
    transition_style: dict[int, int] = field(default_factory=dict)
    transition_selection: dict[int, int] = field(default_factory=dict)
    fade_to_black: dict[int, bool] = field(default_factory=dict)
    fade_to_black_running: dict[int, bool] = field(default_factory=dict)
    # Rate in frames per (M/E, transition style): mix 0, dip 1, wipe 2, DVE 3.
    transition_rates: dict[tuple[int, int], int] = field(default_factory=dict)
    fade_to_black_rate: dict[int, int] = field(default_factory=dict)
    aux: dict[int, int] = field(default_factory=dict)
    keyer_on_air: dict[tuple[int, int], bool] = field(default_factory=dict)
    dsk_on_air: dict[int, bool] = field(default_factory=dict)
    macros: dict[int, Macro] = field(default_factory=dict)
    macro_running: int | None = None
    macro_waiting: bool = False
    multiview: dict[tuple[int, int], int] = field(default_factory=dict)
    power: int | None = None
    video_mode: int | None = None
    streaming: int | None = None
    recording: int | None = None
    recording_time_available: int | None = None
    recording_disks: dict[int, RecordingDisk] = field(default_factory=dict)
    stream_bitrate: int | None = None
    stream_duration: int | None = None  # seconds (SRST)
    # Fairlight dynamics per (input, source): {"compressor": {...}, "limiter": {...}};
    # levels and times are raw (dB * 100, ms * 100, ratio * 100).
    fairlight_dynamics: dict[tuple[int, int], dict[str, dict[str, int | bool]]] = field(
        default_factory=dict
    )
    # Tally: source id -> bit 0 program, bit 1 preview (TlSr).
    tally: dict[int, int] = field(default_factory=dict)
    # Audio tally: is the channel mixed into the program audio (AMTl / FMTl).
    classic_audio_tally: dict[int, bool] = field(default_factory=dict)
    fairlight_audio_tally: dict[tuple[int, int], bool] = field(default_factory=dict)
    stream_cache: int | None = None
    # Camera control values: camera id -> (category, parameter) -> values.
    cameras: dict[int, dict[tuple[int, int], tuple[int, ...]]] = field(default_factory=dict)
    classic_audio: dict[int, AudioInput] = field(default_factory=dict)
    fairlight_inputs: dict[int, AudioInput] = field(default_factory=dict)
    fairlight_sources: dict[tuple[int, int], FairlightSource] = field(default_factory=dict)
    media_players: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    stills: dict[int, str] = field(default_factory=dict)
    clips: dict[int, str] = field(default_factory=dict)
    message: str | None = None
    message_count: int = 0
    init_complete: bool = False

    # -- applying commands -------------------------------------------------

    def apply(self, name: str, data: bytes) -> set[ChangeKey]:
        """Apply one command; return what changed. Raise ProtocolError if malformed."""
        handler = _HANDLERS.get(name)
        if handler is None:
            return set()
        return handler(self, data)

    # -- validation helpers --------------------------------------------------

    def _me_ok(self, me: int) -> bool:
        limit = self.topology.mix_effects if self.topology else MAX_MIX_EFFECTS
        return me < min(limit, MAX_MIX_EFFECTS)

    def _aux_ok(self, aux: int) -> bool:
        limit = self.topology.aux_outputs if self.topology else MAX_AUX
        return aux < min(limit, MAX_AUX)

    def _dsk_ok(self, dsk: int) -> bool:
        limit = self.topology.downstream_keyers if self.topology else MAX_DSKS
        return dsk < min(limit, MAX_DSKS)

    def _keyer_ok(self, me: int, keyer: int) -> bool:
        return self._me_ok(me) and keyer < min(self.me_keyers.get(me, MAX_KEYERS), MAX_KEYERS)

    def _multiview_ok(self, multiviewer: int, window: int) -> bool:
        mv_limit = MAX_MULTIVIEWERS
        if self.topology and self.topology.multiviewers is not None:
            mv_limit = min(self.topology.multiviewers, MAX_MULTIVIEWERS)
        win_limit = min(self.multiview_windows or MAX_MULTIVIEW_WINDOWS, MAX_MULTIVIEW_WINDOWS)
        return multiviewer < mv_limit and window < win_limit

    @staticmethod
    def _set(store: dict, key, value, change: ChangeKey) -> set[ChangeKey]:
        if store.get(key) == value:
            return set()
        store[key] = value
        return {change}

    # -- queries ---------------------------------------------------------------

    def version_at_least(self, major: int, minor: int) -> bool:
        """Return True when the protocol version is at least major.minor."""
        return (self.protocol_version or (0, 0)) >= (major, minor)

    def camera_ids(self) -> list[int]:
        """Camera ids: one per external video input (input 1 is camera 1)."""
        return sorted(
            s.source_id
            for s in self.sources.values()
            if s.internal_type == PORT_EXTERNAL and 1 <= s.source_id <= MAX_CAMERAS
        )

    def aux_output_ids(self) -> list[int]:
        """Source ids of the aux outputs, in aux index order."""
        return sorted(s.source_id for s in self.sources.values() if s.internal_type == PORT_AUX)

    def _uses_specific_aux_bits(self) -> bool:
        return any(
            s.availability is not None
            and s.availability & (AVAIL_AUX1 | AVAIL_AUX2 | AVAIL_WEBCAM_OUT)
            for s in self.sources.values()
        )

    def sources_for_me(self, me: int) -> list[Source]:
        """Sources that can go to program/preview of an M/E."""
        bit = 1 << me
        result = []
        for source in self.sources.values():
            if source.me_availability is not None:
                if source.me_availability & bit:
                    result.append(source)
            elif source.internal_type in (
                PORT_EXTERNAL,
                PORT_BLACK,
                PORT_COLOR_BARS,
                PORT_COLOR_GENERATOR,
                PORT_MEDIA_PLAYER_FILL,
                PORT_MEDIA_PLAYER_KEY,
                PORT_SUPERSOURCE,
            ):
                result.append(source)
        return result

    def sources_for_aux(self, aux: int) -> list[Source]:
        """Sources that can go to an aux output."""
        outputs = self.aux_output_ids()
        bit = AVAIL_AUX
        if self._uses_specific_aux_bits() and aux < len(outputs):
            bit = _SPECIFIC_AUX_BITS.get(outputs[aux], AVAIL_AUX)
        result = []
        for source in self.sources.values():
            if source.availability is not None:
                if source.availability & bit:
                    result.append(source)
            elif source.internal_type not in (PORT_AUX, PORT_AUDIO_MONITOR, PORT_MASK):
                result.append(source)
        return result

    def sources_for_multiview(self) -> list[Source]:
        """Sources that can go to a multiview window."""
        return [
            source
            for source in self.sources.values()
            if source.availability is None or source.availability & AVAIL_MULTIVIEWER
        ]

    def macros_in_use(self) -> list[Macro]:
        """Macro slots that hold a macro, in index order."""
        return [self.macros[index] for index in sorted(self.macros) if self.macros[index].used]


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------


def _ver(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 4, "_ver")
    version = (_u16(data, 0), _u16(data, 2))
    if state.protocol_version == version:
        return set()
    state.protocol_version = version
    return {("identity",)}


def _pin(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 40, "_pin")
    name = clean_text(data[:40])
    model = data[40] if len(data) > 40 else None
    if (state.product_name, state.model_id) == (name, model):
        return set()
    state.product_name, state.model_id = name, model
    return {("identity",)}


def _whoi(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 32, "WhoI")
    unique_id = normalize_unique_id(data[:32].decode("ascii", "replace"))
    if unique_id is None or unique_id == state.unique_id:
        return set()
    state.unique_id = unique_id
    return {("identity",)}


def _top(state: AtemState, data: bytes) -> set[ChangeKey]:
    # From protocol 2.30 on, a multiviewer count sits at byte 6 and shifts the rest.
    shift = 1 if state.protocol_version is None or state.protocol_version > (2, 29) else 0
    _need(data, 11 + shift, "_top")

    def byte(offset: int) -> int | None:
        return data[offset] if offset < len(data) else None

    camera = byte(17 + shift)
    topology = Topology(
        mix_effects=min(data[0], MAX_MIX_EFFECTS),
        sources=data[1],
        downstream_keyers=min(data[2], MAX_DSKS),
        aux_outputs=min(data[3], MAX_AUX),
        mix_minus_outputs=data[4],
        media_players=data[5],
        multiviewers=min(data[6], MAX_MULTIVIEWERS) if shift else None,
        serial_ports=data[6 + shift],
        max_hyperdecks=data[7 + shift],
        dves=data[8 + shift],
        stingers=data[9 + shift],
        super_sources=data[10 + shift],
        talkback_channels=byte(12 + shift),
        camera_control=None if camera is None else camera == 1,
    )
    if state.topology == topology:
        return set()
    state.topology = topology
    return {("topology",)}


def _mec(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "_MeC")
    if data[0] >= MAX_MIX_EFFECTS:
        return set()
    return AtemState._set(state.me_keyers, data[0], min(data[1], MAX_KEYERS), ("topology",))


def _mpl(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "_mpl")
    if state.media_pool == (data[0], data[1]):
        return set()
    state.media_pool = (data[0], data[1])
    return {("topology",)}


def _mac(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 1, "_MAC")
    slots = min(data[0], MAX_MACROS)
    if state.macro_slots == slots:
        return set()
    state.macro_slots = slots
    return {("topology",)}


def _mvc(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 1, "_MvC")
    windows = min(data[0], MAX_MULTIVIEW_WINDOWS)
    if state.multiview_windows == windows:
        return set()
    state.multiview_windows = windows
    return {("topology",)}


def _audio(kind: str) -> Callable[[AtemState, bytes], set[ChangeKey]]:
    def handler(state: AtemState, data: bytes) -> set[ChangeKey]:
        if state.audio_mixer == kind:
            return set()
        state.audio_mixer = kind
        return {("topology",)}

    return handler


def _inpr(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 26, "InPr")
    source_id = _u16(data, 0)
    if source_id not in state.sources and len(state.sources) >= MAX_SOURCES:
        return set()
    long_name = clean_text(data[2:22])
    short_name = clean_text(data[22:26], 8)
    if state.version_at_least(2, 28) and len(data) >= 36:
        source = Source(
            source_id=source_id,
            long_name=long_name,
            short_name=short_name,
            internal_type=data[32],
            port_type=_u16(data, 30),
            availability=data[34],
            me_availability=data[35],
        )
    else:
        source = Source(
            source_id=source_id,
            long_name=long_name,
            short_name=short_name,
            internal_type=internal_type_from_id(source_id),
        )
    return AtemState._set(state.sources, source_id, source, ("sources",))


def _me_source(store_name: str) -> Callable[[AtemState, bytes], set[ChangeKey]]:
    def handler(state: AtemState, data: bytes) -> set[ChangeKey]:
        _need(data, 4, store_name)
        me = data[0]
        if not state._me_ok(me):
            return set()
        return AtemState._set(getattr(state, store_name), me, _u16(data, 2), (store_name, me))

    return handler


def _trps(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "TrPs")
    me = data[0]
    if not state._me_ok(me):
        return set()
    return AtemState._set(state.in_transition, me, data[1] == 1, ("transition", me))


def _trss(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 3, "TrSS")
    me = data[0]
    if not state._me_ok(me):
        return set()
    changes = AtemState._set(state.transition_style, me, data[1], ("transition", me))
    return changes | AtemState._set(state.transition_selection, me, data[2], ("transition", me))


def _ftbs(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 3, "FtbS")
    me = data[0]
    if not state._me_ok(me):
        return set()
    changes = AtemState._set(state.fade_to_black, me, data[1] == 1, ("ftb", me))
    return changes | AtemState._set(state.fade_to_black_running, me, data[2] == 1, ("ftb", me))


def _transition_rate(style: int, name: str) -> Callable[[AtemState, bytes], set[ChangeKey]]:
    # TMxP, TDpP, TWpP, TDvP: M/E at 0, rate in frames at 1.
    def handler(state: AtemState, data: bytes) -> set[ChangeKey]:
        _need(data, 2, name)
        me = data[0]
        if not state._me_ok(me):
            return set()
        return AtemState._set(state.transition_rates, (me, style), data[1], ("transition", me))

    return handler


def _ftbp(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "FtbP")
    me = data[0]
    if not state._me_ok(me):
        return set()
    return AtemState._set(state.fade_to_black_rate, me, data[1], ("ftb", me))


def _auxs(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 4, "AuxS")
    aux = data[0]
    if not state._aux_ok(aux):
        return set()
    return AtemState._set(state.aux, aux, _u16(data, 2), ("aux", aux))


def _keon(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 3, "KeOn")
    me, keyer = data[0], data[1]
    if not state._keyer_ok(me, keyer):
        return set()
    return AtemState._set(state.keyer_on_air, (me, keyer), data[2] == 1, ("keyer", me, keyer))


def _dsks(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "DskS")
    dsk = data[0]
    if not state._dsk_ok(dsk):
        return set()
    return AtemState._set(state.dsk_on_air, dsk, data[1] == 1, ("dsk", dsk))


def _mprp(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 8, "MPrp")
    index = _u16(data, 0)
    if index >= min(state.macro_slots or MAX_MACROS, MAX_MACROS):
        return set()
    name_length, description_length = _u16(data, 4), _u16(data, 6)
    name = clean_text(data[8 : 8 + name_length])
    description = clean_text(data[8 + name_length : 8 + name_length + description_length], 255)
    macro = Macro(index=index, name=name, description=description, used=data[2] == 1)
    return AtemState._set(state.macros, index, macro, ("macros",))


def _mrpr(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 4, "MRPr")
    running = bool(data[0] & 1)
    index = _u16(data, 2) if running else None
    waiting = bool(data[0] & 2)
    if (state.macro_running, state.macro_waiting) == (index, waiting):
        return set()
    state.macro_running, state.macro_waiting = index, waiting
    return {("macro_run",)}


def _mvin(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 4, "MvIn")
    multiviewer, window = data[0], data[1]
    if not state._multiview_ok(multiviewer, window):
        return set()
    key = (multiviewer, window)
    return AtemState._set(state.multiview, key, _u16(data, 2), ("multiview", multiviewer, window))


def _scalar(attribute: str, change: str) -> Callable[[AtemState, bytes], set[ChangeKey]]:
    def handler(state: AtemState, data: bytes) -> set[ChangeKey]:
        _need(data, 1, attribute)
        if getattr(state, attribute) == data[0]:
            return set()
        setattr(state, attribute, data[0])
        return {(change,)}

    return handler


def _strs(state: AtemState, data: bytes) -> set[ChangeKey]:
    # One flag word: status bits and error bits together.
    _need(data, 2, "StRS")
    value = _u16(data, 0)
    if state.streaming == value:
        return set()
    state.streaming = value
    return {("streaming",)}


def _rtms(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "RTMS")
    value = _u16(data, 0)
    available = struct.unpack_from(">I", data, 4)[0] if len(data) >= 8 else None
    if available == 0xFFFFFFFF:
        available = None
    if (state.recording, state.recording_time_available) == (value, available):
        return set()
    state.recording, state.recording_time_available = value, available
    return {("recording",)}


def _rtmd(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 10, "RTMD")
    disk_id = struct.unpack_from(">I", data, 0)[0]
    status = _u16(data, 8)
    if status & 0x20:  # deleted
        if state.recording_disks.pop(disk_id, None) is None:
            return set()
        return {("recording",)}
    if disk_id not in state.recording_disks and len(state.recording_disks) >= MAX_DISKS:
        return set()
    disk = RecordingDisk(
        disk_id=disk_id,
        status=status,
        name=clean_text(data[10:74]),
        time_available=struct.unpack_from(">I", data, 4)[0],
    )
    return AtemState._set(state.recording_disks, disk_id, disk, ("recording",))


def _amip(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 9, "AMIP")
    index = _u16(data, 0)
    if index not in state.classic_audio and len(state.classic_audio) >= MAX_AUDIO_INPUTS:
        return set()
    audio = AudioInput(
        index=index,
        source_type=data[2],
        port_type=_u16(data, 6),
        mix_option=data[8],
        gain=_u16(data, 10) if len(data) >= 14 else None,
        balance=struct.unpack_from(">h", data, 12)[0] if len(data) >= 14 else None,
    )
    old = state.classic_audio.get(index)
    state.classic_audio[index] = audio
    if old is None:
        return {("audio_inputs",), ("audio", index)}
    return set() if old == audio else {("audio", index)}


def _faip(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 8, "FAIP")
    index = _u16(data, 0)
    if index not in state.fairlight_inputs and len(state.fairlight_inputs) >= MAX_AUDIO_INPUTS:
        return set()
    audio = AudioInput(index=index, source_type=data[2], port_type=_u16(data, 6))
    return AtemState._set(state.fairlight_inputs, index, audio, ("audio_inputs",))


def _fasp(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 50, "FASP")
    index = _u16(data, 0)
    source = struct.unpack_from(">q", data, 8)[0]
    key = (index, source)
    if key not in state.fairlight_sources and len(state.fairlight_sources) >= MAX_AUDIO_SOURCES:
        return set()
    # Layout checked on a Mini Extreme: source type 16, max delay 17, delay 18
    # (frames), input gain 20, EQ on 29, EQ gain 32, make-up 36, balance 40,
    # fader 44 (gains in dB * 100), mix options 48/49.
    item = FairlightSource(
        index=index,
        source=source,
        supported_mix_options=data[48],
        mix_option=data[49],
        source_type=data[16],
        max_delay=data[17],
        delay=data[18],
        gain=struct.unpack_from(">i", data, 20)[0],
        eq_enabled=data[29] == 1,
        eq_gain=struct.unpack_from(">i", data, 32)[0],
        makeup_gain=struct.unpack_from(">i", data, 36)[0],
        balance=struct.unpack_from(">h", data, 40)[0],
        fader=struct.unpack_from(">i", data, 44)[0],
    )
    old = state.fairlight_sources.get(key)
    state.fairlight_sources[key] = item
    if old is None:
        return {("audio_inputs",), ("audio", index, source)}
    return set() if old == item else {("audio", index, source)}


def _compressor(data: bytes) -> dict[str, int | bool]:
    # AICP: enabled 16, threshold 20, ratio 24 (16 bit), attack 28, hold 32, release 36.
    _need(data, 40, "AICP")
    threshold, ratio, attack, hold, release = struct.unpack_from(">ih2xiii", data, 20)
    return {"enabled": data[16] == 1, "threshold": threshold, "ratio": ratio,
            "attack": attack, "hold": hold, "release": release}  # fmt: skip


def _limiter(data: bytes) -> dict[str, int | bool]:
    # AILP: enabled 16, threshold 20, attack 24, hold 28, release 32.
    _need(data, 36, "AILP")
    threshold, attack, hold, release = struct.unpack_from(">iiii", data, 20)
    return {"enabled": data[16] == 1, "threshold": threshold, "attack": attack,
            "hold": hold, "release": release}  # fmt: skip


def _expander(data: bytes) -> dict[str, int | bool]:
    # AIXP: enabled 16, gate 17, threshold 20, range 24, ratio 26 (16 bit),
    # attack 28, hold 32, release 36.
    _need(data, 40, "AIXP")
    threshold, level_range, ratio, attack, hold, release = struct.unpack_from(">ihhiii", data, 20)
    return {"enabled": data[16] == 1, "gate": data[17] == 1, "threshold": threshold,
            "range": level_range, "ratio": ratio, "attack": attack, "hold": hold,
            "release": release}  # fmt: skip


def _dynamics(
    kind: str, decode: Callable[[bytes], dict[str, int | bool]]
) -> Callable[[AtemState, bytes], set[ChangeKey]]:
    # AICP (compressor), AILP (limiter): input 0, source 8, then the settings.
    def handler(state: AtemState, data: bytes) -> set[ChangeKey]:
        values = decode(data)
        key = (_u16(data, 0), struct.unpack_from(">q", data, 8)[0])
        if key not in state.fairlight_dynamics:
            if len(state.fairlight_dynamics) >= MAX_AUDIO_SOURCES:
                return set()
            state.fairlight_dynamics[key] = {}
        return AtemState._set(state.fairlight_dynamics[key], kind, values, ("audio", *key))

    return handler


def _tlsr(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Tally by source: count, then per source its id and flags (program 1, preview 2).
    _need(data, 2, "TlSr")
    count = min(_u16(data, 0), MAX_SOURCES, (len(data) - 2) // 3)
    tally = {}
    for i in range(count):
        flags = data[4 + i * 3] & 0x03
        if flags:
            tally[_u16(data, 2 + i * 3)] = flags
    if tally == state.tally:
        return set()
    state.tally = tally
    return {("tally",)}


def _amtl(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Classic audio tally: count, then per input its index and "mixed in".
    _need(data, 2, "AMTl")
    count = min(_u16(data, 0), MAX_AUDIO_INPUTS, (len(data) - 2) // 3)
    tally = {_u16(data, 2 + i * 3): data[4 + i * 3] == 1 for i in range(count)}
    if tally == state.classic_audio_tally:
        return set()
    state.classic_audio_tally = tally
    return {("audio_tally",)}


def _fmtl(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Fairlight tally: count, 6 bytes padding, then per source 11 bytes:
    # source (64 bit), input index, "mixed in". Checked on a Mini Extreme.
    _need(data, 2, "FMTl")
    count = min(_u16(data, 0), MAX_AUDIO_SOURCES, max(0, (len(data) - 8) // 11))
    tally = {}
    for i in range(count):
        offset = 8 + i * 11
        source = struct.unpack_from(">q", data, offset)[0]
        tally[(_u16(data, offset + 8), source)] = data[offset + 10] == 1
    if tally == state.fairlight_audio_tally:
        return set()
    state.fairlight_audio_tally = tally
    return {("audio_tally",)}


def _srst(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Stream duration: hours, minutes, seconds, frames.
    _need(data, 4, "SRST")
    seconds = data[0] * 3600 + data[1] * 60 + data[2]
    if state.stream_duration == seconds:
        return set()
    state.stream_duration = seconds
    return {("stream_duration",)}


def _fasd(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 16, "FASD")
    key = (_u16(data, 0), struct.unpack_from(">q", data, 8)[0])
    if state.fairlight_sources.pop(key, None) is None:
        return set()
    return {("audio_inputs",)}


def _mpce(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 4, "MPCE")
    player = data[0]
    limit = state.topology.media_players if state.topology else 8
    if player >= min(limit, 8):
        return set()
    value = (data[1], data[2], data[3])
    return AtemState._set(state.media_players, player, value, ("media_player", player))


def _mpfe(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 24, "MPfe")
    if data[0] != 0:  # bank 0 holds the stills
        return set()
    index = _u16(data, 2)
    if index >= MAX_STILLS:
        return set()
    if data[4] != 1:
        if state.stills.pop(index, None) is None:
            return set()
        return {("media_pool",)}
    name = clean_text(data[24 : 24 + data[23]]) or f"Still {index + 1}"
    return AtemState._set(state.stills, index, name, ("media_pool",))


def _mpcs(state: AtemState, data: bytes) -> set[ChangeKey]:
    _need(data, 2, "MPCS")
    index = data[0]
    if index >= MAX_CLIPS:
        return set()
    if data[1] != 1:
        if state.clips.pop(index, None) is None:
            return set()
        return {("media_pool",)}
    name = clean_text(data[2:66]) or f"Clip {index + 1}"
    return AtemState._set(state.clips, index, name, ("media_pool",))


def _srss(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Stream statistics: encoder bitrate (bit/s) and cache use (%).
    _need(data, 6, "SRSS")
    bitrate = struct.unpack_from(">I", data, 0)[0]
    cache = min(_u16(data, 4), 100)
    if (state.stream_bitrate, state.stream_cache) == (bitrate, cache):
        return set()
    state.stream_bitrate, state.stream_cache = bitrate, cache
    return {("stream_stats",)}


# Camera control data types (Blackmagic camera control protocol).
CAMERA_VOID = 0
CAMERA_INT8 = 1
CAMERA_INT16 = 2
CAMERA_INT32 = 3
CAMERA_FIXED16 = 0x80
_CAMERA_FORMATS = {
    CAMERA_VOID: (4, ">b", 1),
    CAMERA_INT8: (4, ">b", 1),
    CAMERA_INT16: (6, ">h", 2),
    CAMERA_FIXED16: (6, ">h", 2),
    CAMERA_INT32: (8, ">i", 4),
}


def _ccdp(state: AtemState, data: bytes) -> set[ChangeKey]:
    # Camera, category, parameter, data type; element counts per size at
    # 4 (8 bit), 6 (16 bit), 8 (32 bit); values from 16. Checked on a Mini
    # Extreme: the switcher echoes every camera command this way.
    _need(data, 16, "CCdP")
    camera, category, parameter, kind = data[0], data[1], data[2], data[3]
    layout = _CAMERA_FORMATS.get(kind)
    if layout is None or not 1 <= camera <= MAX_CAMERAS:
        return set()
    count_at, fmt, size = layout
    count = _u16(data, count_at)
    if count > MAX_CAMERA_VALUES or len(data) < 16 + count * size:
        return set()
    values = tuple(struct.unpack_from(fmt, data, 16 + i * size)[0] for i in range(count))
    params = state.cameras.setdefault(camera, {})
    key = (category, parameter)
    if key not in params and len(params) >= MAX_CAMERA_PARAMETERS:
        return set()
    return AtemState._set(params, key, values, ("camera", camera))


def _warn(state: AtemState, data: bytes) -> set[ChangeKey]:
    state.message = clean_text(data, MAX_MESSAGE_LENGTH)
    state.message_count += 1
    return {("message",)}


def _incm(state: AtemState, data: bytes) -> set[ChangeKey]:
    if state.init_complete:
        return set()
    state.init_complete = True
    return {("init",)}


_HANDLERS: dict[str, Callable[[AtemState, bytes], set[ChangeKey]]] = {
    "_ver": _ver,
    "_pin": _pin,
    "WhoI": _whoi,
    "_top": _top,
    "_MeC": _mec,
    "_mpl": _mpl,
    "_MAC": _mac,
    "_MvC": _mvc,
    "_AMC": _audio("classic"),
    "_FAC": _audio("fairlight"),
    "InPr": _inpr,
    "PrgI": _me_source("program"),
    "PrvI": _me_source("preview"),
    "TrPs": _trps,
    "TrSS": _trss,
    "FtbS": _ftbs,
    "TMxP": _transition_rate(0, "TMxP"),
    "TDpP": _transition_rate(1, "TDpP"),
    "TWpP": _transition_rate(2, "TWpP"),
    "TDvP": _transition_rate(3, "TDvP"),
    "FtbP": _ftbp,
    "SRSS": _srss,
    "CCdP": _ccdp,
    "AuxS": _auxs,
    "KeOn": _keon,
    "DskS": _dsks,
    "MPrp": _mprp,
    "MRPr": _mrpr,
    "MvIn": _mvin,
    "Powr": _scalar("power", "power"),
    "VidM": _scalar("video_mode", "video_mode"),
    "StRS": _strs,
    "RTMS": _rtms,
    "RTMD": _rtmd,
    "AMIP": _amip,
    "FAIP": _faip,
    "FASP": _fasp,
    "FASD": _fasd,
    "AICP": _dynamics("compressor", _compressor),
    "AILP": _dynamics("limiter", _limiter),
    "AIXP": _dynamics("expander", _expander),
    "TlSr": _tlsr,
    "AMTl": _amtl,
    "FMTl": _fmtl,
    "SRST": _srst,
    "MPCE": _mpce,
    "MPfe": _mpfe,
    "MPCS": _mpcs,
    "Warn": _warn,
    "InCm": _incm,
}

KNOWN_COMMANDS = frozenset(_HANDLERS)


def normalize_unique_id(value: str | None) -> str | None:
    """Return a lowercase hex unique id (6-64 characters), or None."""
    if not value:
        return None
    text = value.strip().lower()
    if 6 <= len(text) <= 64 and all(ch in "0123456789abcdef" for ch in text):
        return text
    return None

"""Commands we send to the switcher.

Each function returns one encoded command. Padding bytes are always zero.
All of these were tried on an ATEM Mini Extreme and an ATEM 2 M/E
Production Studio 4K. The switcher silently ignores requests it cannot do
(an unknown source, a source that is not allowed on an output), and for a
few it sends a "Warn" text instead.
"""

from __future__ import annotations

import struct

from .packets import build_command
from .state import (
    CAMERA_FIXED16,
    CAMERA_INT8,
    CAMERA_INT16,
    CAMERA_INT32,
    CAMERA_VOID,
    MAX_AUX,
    MAX_CAMERA_VALUES,
    MAX_CAMERAS,
    MAX_DSKS,
    MAX_KEYERS,
    MAX_MACROS,
    MAX_MIX_EFFECTS,
)

MACRO_ACTION_RUN = 0
MACRO_ACTION_STOP = 1
_NO_MACRO = 0xFFFF


def _index(value: int, limit: int, what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value < limit:
        raise ValueError(f"{what} out of range: {value!r}")
    return value


def _source(value: int) -> bytes:
    return struct.pack(">H", _index(value, 0x10000, "source"))


def program_input(me: int, source: int) -> bytes:
    """Put a source on program of an M/E (a hard cut)."""
    return build_command("CPgI", bytes([_index(me, MAX_MIX_EFFECTS, "M/E"), 0]) + _source(source))


def preview_input(me: int, source: int) -> bytes:
    """Put a source on preview of an M/E."""
    return build_command("CPvI", bytes([_index(me, MAX_MIX_EFFECTS, "M/E"), 0]) + _source(source))


def cut(me: int) -> bytes:
    """Cut on an M/E (follows its next-transition selection)."""
    return build_command("DCut", bytes([_index(me, MAX_MIX_EFFECTS, "M/E"), 0, 0, 0]))


def auto_transition(me: int) -> bytes:
    """Run the auto transition on an M/E."""
    return build_command("DAut", bytes([_index(me, MAX_MIX_EFFECTS, "M/E"), 0, 0, 0]))


def fade_to_black(me: int) -> bytes:
    """Toggle fade to black on an M/E."""
    return build_command("FtbA", bytes([_index(me, MAX_MIX_EFFECTS, "M/E"), 0, 0, 0]))


def aux_source(aux: int, source: int) -> bytes:
    """Route a source to an aux output."""
    return build_command("CAuS", bytes([1, _index(aux, MAX_AUX, "aux")]) + _source(source))


def keyer_on_air(me: int, keyer: int, on_air: bool) -> bytes:
    """Put an upstream keyer on or off air."""
    return build_command(
        "CKOn",
        bytes(
            [
                _index(me, MAX_MIX_EFFECTS, "M/E"),
                _index(keyer, MAX_KEYERS, "keyer"),
                1 if on_air else 0,
                0,
            ]
        ),
    )


def dsk_on_air(dsk: int, on_air: bool) -> bytes:
    """Put a downstream keyer on or off air."""
    return build_command("CDsL", bytes([_index(dsk, MAX_DSKS, "DSK"), 1 if on_air else 0, 0, 0]))


def macro_run(index: int) -> bytes:
    """Run a macro."""
    return build_command(
        "MAct", struct.pack(">HBB", _index(index, MAX_MACROS, "macro"), MACRO_ACTION_RUN, 0)
    )


def macro_stop() -> bytes:
    """Stop the running macro."""
    return build_command("MAct", struct.pack(">HBB", _NO_MACRO, MACRO_ACTION_STOP, 0))


def multiview_source(multiviewer: int, window: int, source: int) -> bytes:
    """Route a source to a multiview window."""
    return build_command(
        "CMvI",
        bytes([_index(multiviewer, 16, "multiviewer"), _index(window, 64, "window")])
        + _source(source),
    )


def streaming(on: bool) -> bytes:
    """Start or stop streaming (uses the stream settings stored in the switcher)."""
    return build_command("StrR", bytes([1 if on else 0, 0, 0, 0]))


def recording(on: bool) -> bytes:
    """Start or stop recording to the active disk."""
    return build_command("RcTM", bytes([1 if on else 0, 0, 0, 0]))


def classic_audio_mix_option(index: int, option: int) -> bytes:
    """Classic audio: off (0), on (1) or audio follow video (2). Only the mix option is set."""
    return build_command(
        "CAMI",
        bytes([0x01, 0])
        + struct.pack(">H", _index(index, 0x10000, "audio input"))
        + bytes([_index(option, 3, "mix option")])
        + bytes(7),
    )


def fairlight_mix_option(index: int, source: int, option: int) -> bytes:
    """Fairlight: source off (1), on (2) or audio follow video (4). Only the mix option is set."""
    if option not in (1, 2, 4):
        raise ValueError(f"mix option out of range: {option!r}")
    if not -(2**63) <= source < 2**63:
        raise ValueError(f"source out of range: {source!r}")
    data = bytearray(48)
    struct.pack_into(">HH", data, 0, 0x0100, _index(index, 0x10000, "audio input"))
    struct.pack_into(">q", data, 8, source)
    data[44] = option
    return build_command("CFSP", bytes(data))


def media_player_still(player: int, still: int) -> bytes:
    """Load a still from the media pool into a media player."""
    return build_command(
        "MPSS",
        bytes(
            [0x03, _index(player, 8, "media player"), 1, _index(still, 256, "still"), 0, 0, 0, 0]
        ),
    )


def media_player_clip(player: int, clip: int) -> bytes:
    """Load a clip from the media pool into a media player."""
    return build_command(
        "MPSS",
        bytes([0x05, _index(player, 8, "media player"), 2, 0, _index(clip, 16, "clip"), 0, 0, 0]),
    )


# Transition styles whose rate can be set, with their command.
_RATE_COMMANDS = {0: "CTMx", 1: "CTDp", 2: "CTWp", 3: "CTDv"}
MAX_RATE = 250


def transition_rate(me: int, style: int, rate: int) -> bytes:
    """Set the rate (frames) of a transition style: mix 0, dip 1, wipe 2, DVE 3."""
    me = _index(me, MAX_MIX_EFFECTS, "M/E")
    if style not in _RATE_COMMANDS:
        raise ValueError(f"transition style without a rate: {style!r}")
    rate = _index(rate, MAX_RATE + 1, "rate")
    if rate < 1:
        raise ValueError("rate out of range: 0")
    name = _RATE_COMMANDS[style]
    if style == 0:
        return build_command(name, bytes([me, rate, 0, 0]))
    if style == 1:
        return build_command(name, bytes([1, me, rate, 0, 0, 0, 0, 0]))
    # Wipe and DVE: 16-bit field mask (bit 0 = rate), then M/E and rate.
    return build_command(name, struct.pack(">HBB", 1, me, rate) + bytes(16))


def fade_to_black_rate(me: int, rate: int) -> bytes:
    """Set the fade to black rate (frames) of an M/E."""
    me = _index(me, MAX_MIX_EFFECTS, "M/E")
    rate = _index(rate, MAX_RATE + 1, "rate")
    if rate < 1:
        raise ValueError("rate out of range: 0")
    return build_command("FtbC", bytes([1, me, rate, 0]))


_CAMERA_PACK = {
    CAMERA_VOID: (0, ">b", -128, 127),
    CAMERA_INT8: (0, ">b", -128, 127),
    CAMERA_INT16: (1, ">h", -32768, 32767),
    CAMERA_FIXED16: (1, ">h", -32768, 32767),
    CAMERA_INT32: (2, ">i", -(2**31), 2**31 - 1),
}


def camera_control(
    camera: int, category: int, parameter: int, kind: int, values: tuple[int, ...] = ()
) -> bytes:
    """Send a camera control value (absolute) to a camera id.

    Layout: camera, category, parameter, 0 (absolute), data type, padding,
    element counts for 8/16/32/64-bit values and strings, values from 16.
    Fixed-point values are value * 2048.
    """
    camera = _index(camera, MAX_CAMERAS + 1, "camera")
    if camera < 1:
        raise ValueError("camera out of range: 0")
    category = _index(category, 256, "category")
    parameter = _index(parameter, 256, "parameter")
    if kind not in _CAMERA_PACK:
        raise ValueError(f"camera data type not supported: {kind!r}")
    if len(values) > MAX_CAMERA_VALUES or (kind == CAMERA_VOID and values):
        raise ValueError("wrong number of camera values")
    slot, fmt, low, high = _CAMERA_PACK[kind]
    counts = [0, 0, 0, 0, 0]
    counts[slot] = len(values)
    data = b""
    for value in values:
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"camera value out of range: {value!r}")
        data += struct.pack(fmt, value)
    data = data.ljust(max(8, (len(data) + 7) // 8 * 8), b"\0")
    header = struct.pack(">BBBBBx5H", camera, category, parameter, 0, kind, *counts)
    return build_command("CCmd", header + data)


def transition_style(me: int, style: int) -> bytes:
    """Select the transition style of an M/E: mix 0, dip 1, wipe 2, DVE 3, stinger 4."""
    me = _index(me, MAX_MIX_EFFECTS, "M/E")
    style = _index(style, 5, "transition style")
    # Field mask 1 = style; the next-transition selection is left alone.
    return build_command("CTTp", bytes([1, me, style, 0]))


FAIRLIGHT_FADER_RANGE = (-10000, 1000)  # dB * 100
FAIRLIGHT_GAIN_RANGE = (-10000, 600)  # dB * 100
BALANCE_RANGE = (-10000, 10000)
CLASSIC_GAIN_MAX = 65381  # +6 dB


def _in(value: int, limits: tuple[int, int], what: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not limits[0] <= value <= limits[1]:
        raise ValueError(f"{what} out of range: {value!r}")
    return value


def fairlight_source(
    index: int,
    source: int,
    *,
    fader: int | None = None,
    gain: int | None = None,
    balance: int | None = None,
    eq: bool | None = None,
    delay: int | None = None,
    eq_gain: int | None = None,
    makeup_gain: int | None = None,
) -> bytes:
    """Set fader, input gain, EQ gain, make-up gain (all dB * 100), balance, EQ on/off
    or delay (frames, only on sources that have a delay) of a source.

    Only the given values change (field mask), as on the Mini Extreme.
    """
    _source_ok(source)
    data = bytearray(48)
    mask = 0
    if delay is not None:
        mask |= 0x01
        data[16] = _in(delay, (0, 255), "delay")
    if gain is not None:
        mask |= 0x02
        struct.pack_into(">i", data, 20, _in(gain, FAIRLIGHT_GAIN_RANGE, "gain"))
    if eq is not None:
        mask |= 0x08
        data[26] = 1 if eq else 0
    if eq_gain is not None:
        mask |= 0x10
        struct.pack_into(">i", data, 28, _in(eq_gain, (-2000, 2000), "EQ gain"))
    if makeup_gain is not None:
        mask |= 0x20
        struct.pack_into(">i", data, 32, _in(makeup_gain, (0, 2000), "make-up gain"))
    if balance is not None:
        mask |= 0x40
        struct.pack_into(">h", data, 36, _in(balance, BALANCE_RANGE, "balance"))
    if fader is not None:
        mask |= 0x80
        struct.pack_into(">i", data, 40, _in(fader, FAIRLIGHT_FADER_RANGE, "fader"))
    if not mask:
        raise ValueError("nothing to set")
    struct.pack_into(">HH", data, 0, mask, _index(index, 0x10000, "audio input"))
    struct.pack_into(">q", data, 8, source)
    return build_command("CFSP", bytes(data))


def _source_ok(source: int) -> int:
    if not isinstance(source, int) or not -(2**63) <= source < 2**63:
        raise ValueError(f"source out of range: {source!r}")
    return source


def fairlight_compressor(
    index: int,
    source: int,
    *,
    enabled: bool | None = None,
    threshold: int | None = None,
    ratio: int | None = None,
    attack: int | None = None,
    hold: int | None = None,
    release: int | None = None,
) -> bytes:
    """Compressor of a Fairlight source: on/off, threshold (dB * 100), ratio (* 100),
    attack, hold and release (ms * 100). Only the given values change."""
    data = bytearray(40)
    mask = 0
    if enabled is not None:
        mask |= 0x01
        data[16] = 1 if enabled else 0
    for bit, offset, fmt, value, limits in (
        (0x02, 20, ">i", threshold, (-10000, 0)),
        (0x04, 24, ">h", ratio, (100, 2000)),
        (0x08, 28, ">i", attack, (1, 100000)),
        (0x10, 32, ">i", hold, (0, 500000)),
        (0x20, 36, ">i", release, (1, 500000)),
    ):
        if value is not None:
            mask |= bit
            struct.pack_into(fmt, data, offset, _in(value, limits, "compressor value"))
    if not mask:
        raise ValueError("nothing to set")
    data[0] = mask
    struct.pack_into(">H", data, 2, _index(index, 0x10000, "audio input"))
    struct.pack_into(">q", data, 8, _source_ok(source))
    return build_command("CICP", bytes(data))


def fairlight_limiter(
    index: int,
    source: int,
    *,
    enabled: bool | None = None,
    threshold: int | None = None,
    attack: int | None = None,
    hold: int | None = None,
    release: int | None = None,
) -> bytes:
    """Limiter of a Fairlight source: on/off, threshold (dB * 100), attack, hold and
    release (ms * 100). Only the given values change."""
    data = bytearray(36)
    mask = 0
    if enabled is not None:
        mask |= 0x01
        data[16] = 1 if enabled else 0
    for bit, offset, value, limits in (
        (0x02, 20, threshold, (-10000, 0)),
        (0x04, 24, attack, (1, 100000)),
        (0x08, 28, hold, (0, 500000)),
        (0x10, 32, release, (1, 500000)),
    ):
        if value is not None:
            mask |= bit
            struct.pack_into(">i", data, offset, _in(value, limits, "limiter value"))
    if not mask:
        raise ValueError("nothing to set")
    data[0] = mask
    struct.pack_into(">H", data, 2, _index(index, 0x10000, "audio input"))
    struct.pack_into(">q", data, 8, _source_ok(source))
    return build_command("CILP", bytes(data))


def fairlight_expander(index: int, source: int, *, enabled: bool) -> bytes:
    """Switch the expander (compander) of a Fairlight source on or off."""
    data = bytearray(40)
    data[0] = 1  # field mask: enabled
    struct.pack_into(">H", data, 2, _index(index, 0x10000, "audio input"))
    struct.pack_into(">q", data, 8, _source_ok(source))
    data[16] = 1 if enabled else 0
    return build_command("CIXP", bytes(data))


def classic_audio(index: int, *, gain: int | None = None, balance: int | None = None) -> bytes:
    """Classic audio: fader gain (raw, 32768 = 0 dB) and/or balance (-10000..10000)."""
    data = bytearray(12)
    mask = 0
    if gain is not None:
        mask |= 0x02
        struct.pack_into(">H", data, 6, _in(gain, (0, CLASSIC_GAIN_MAX), "gain"))
    if balance is not None:
        mask |= 0x04
        struct.pack_into(">h", data, 8, _in(balance, BALANCE_RANGE, "balance"))
    if not mask:
        raise ValueError("nothing to set")
    data[0] = mask
    struct.pack_into(">H", data, 2, _index(index, 0x10000, "audio input"))
    return build_command("CAMI", bytes(data))

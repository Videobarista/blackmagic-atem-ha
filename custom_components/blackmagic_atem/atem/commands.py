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

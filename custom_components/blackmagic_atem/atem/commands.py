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
from .state import MAX_AUX, MAX_DSKS, MAX_KEYERS, MAX_MACROS, MAX_MIX_EFFECTS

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

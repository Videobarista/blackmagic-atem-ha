"""Lookup tables for values the switcher reports as numbers."""

from __future__ import annotations

# Model byte of "_pin".
MODEL_NAMES: dict[int, str] = {
    0x01: "Television Studio",
    0x02: "1 M/E Production Switcher",
    0x03: "2 M/E Production Switcher",
    0x04: "Production Studio 4K",
    0x05: "1 M/E Production Studio 4K",
    0x06: "2 M/E Production Studio 4K",
    0x07: "2 M/E Broadcast Studio 4K",
    0x08: "Television Studio HD",
    0x09: "Television Studio Pro HD",
    0x0A: "Television Studio Pro 4K",
    0x0B: "Constellation",
    0x0C: "Constellation 8K",
    0x0D: "Mini",
    0x0E: "Mini Pro",
    0x0F: "Mini Pro ISO",
    0x10: "Mini Extreme",
    0x11: "Mini Extreme ISO",
    0x12: "1 M/E Constellation HD",
    0x13: "2 M/E Constellation HD",
    0x14: "4 M/E Constellation HD",
    0x15: "SDI",
    0x16: "SDI Pro ISO",
    0x17: "SDI Extreme ISO",
    0x1A: "Television Studio HD8",
    0x1B: "Television Studio HD8 ISO",
    0x1C: "1 M/E Constellation 4K",
    0x1D: "2 M/E Constellation 4K",
    0x1E: "4 M/E Constellation 4K",
    0x1F: "4 M/E Constellation 4K Plus",
    0x20: "Television Studio 4K8",
    0x21: "Mini Extreme ISO G2",
}

# Models with two power supply inputs (the "Powr" bits only make sense for those).
_DUAL_SUPPLY_MODELS = {0x03, 0x06, 0x07, 0x0B, 0x0C, 0x13, 0x14, 0x1D, 0x1E, 0x1F}


def power_supply_count(model_id: int | None) -> int:
    """Number of power supply inputs of a model."""
    return 2 if model_id in _DUAL_SUPPLY_MODELS else 1


# "VidM" values.
VIDEO_MODES: dict[int, str] = {
    0: "525i59.94 NTSC",
    1: "625i50 PAL",
    2: "525i59.94 NTSC 16:9",
    3: "625i50 PAL 16:9",
    4: "720p50",
    5: "720p59.94",
    6: "1080i50",
    7: "1080i59.94",
    8: "1080p23.98",
    9: "1080p24",
    10: "1080p25",
    11: "1080p29.97",
    12: "1080p50",
    13: "1080p59.94",
    14: "2160p23.98",
    15: "2160p24",
    16: "2160p25",
    17: "2160p29.97",
    18: "2160p50",
    19: "2160p59.94",
    20: "4320p23.98",
    21: "4320p24",
    22: "4320p25",
    23: "4320p29.97",
    24: "4320p50",
    25: "4320p59.94",
    26: "1080p30",
    27: "1080p60",
}


def frame_rate(video_mode: int | None) -> float | None:
    """Frames per second of a video mode (interlaced: frames, not fields)."""
    name = VIDEO_MODES.get(video_mode) if video_mode is not None else None
    if not name:
        return None
    scan = "p" if "p" in name.split()[0] else "i"
    try:
        rate = float(name.split()[0].split(scan, 1)[1])
    except (IndexError, ValueError):
        return None
    return rate / 2 if scan == "i" else rate


# "TrSS" transition style.
TRANSITION_STYLES: dict[int, str] = {0: "mix", 1: "dip", 2: "wipe", 3: "dve", 4: "stinger"}

# "StRS" and "RTMS" are one flag word each: state bits and error bits together.
STREAMING_STATES = ["idle", "connecting", "streaming", "stopping"]
RECORDING_STATES = ["idle", "recording", "stopping"]
RECORDING_ERRORS = [
    "none",
    "no_media",
    "media_full",
    "media_error",
    "media_unformatted",
    "dropping_frames",
    "unknown",
]


def streaming_state(raw: int) -> str:
    """State name from the StRS flags."""
    if raw & 0x20:
        return "stopping"
    if raw & 0x04:
        return "streaming"
    if raw & 0x02:
        return "connecting"
    return "idle"


def streaming_error(raw: int) -> str | None:
    """Error name from the StRS flags, None when fine."""
    if raw & 0x8000:
        return "unknown"
    if raw & 0x10:
        return "invalid_state"
    return None


def recording_state(raw: int) -> str:
    """State name from the RTMS flags."""
    if raw & 0x80:
        return "stopping"
    if raw & 0x01:
        return "recording"
    return "idle"


def recording_error(raw: int) -> str:
    """Error name from the RTMS flags ("none" when a disk is ready)."""
    for bit, name in (
        (0x8000, "unknown"),
        (0x20, "dropping_frames"),
        (0x10, "media_unformatted"),
        (0x08, "media_error"),
        (0x04, "media_full"),
    ):
        if raw & bit:
            return name
    return "none" if raw & 0x02 else "no_media"


# Recording disk status (RTMD).
DISK_STATES: dict[int, str] = {1: "idle", 2: "unformatted", 4: "active", 8: "recording"}

# Audio mix options: classic audio (AMIP/CAMI) and Fairlight (FASP/CFSP) number them differently.
CLASSIC_MIX_OPTIONS: dict[int, str] = {0: "off", 1: "on", 2: "afv"}
FAIRLIGHT_MIX_OPTIONS: dict[int, str] = {1: "off", 2: "on", 4: "afv"}

# External port types of audio inputs.
AUDIO_PORT_NAMES: dict[int, str] = {
    0x0020: "XLR",
    0x0040: "AES/EBU",
    0x0080: "RCA",
    0x0200: "TS jack",
    0x0400: "MADI",
    0x0800: "TRS jack",
    0x1000: "RJ45",
}

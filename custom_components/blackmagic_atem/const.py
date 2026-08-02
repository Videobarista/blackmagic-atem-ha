"""Constants for the Blackmagic ATEM Switcher integration."""
from __future__ import annotations

DOMAIN = "blackmagic_atem"

MANUFACTURER = "Blackmagic Design"

SIGNAL_ATEM_UPDATE = "blackmagic_atem_update_{}"

CONNECT_TIMEOUT = 15.0
PROBE_TIMEOUT = 10.0

# ---------------------------------------------------------------------------
# ATEM protocol video source ids (stable across all ATEM models)
# ---------------------------------------------------------------------------
SOURCE_BLACK = 0
SOURCE_COLOR_BARS = 1000
SOURCE_COLOR_1 = 2001
SOURCE_COLOR_2 = 2002
SOURCE_MEDIA_PLAYER_1 = 3010
SOURCE_MEDIA_PLAYER_1_KEY = 3011
SOURCE_MEDIA_PLAYER_2 = 3020
SOURCE_MEDIA_PLAYER_2_KEY = 3021
SOURCE_SUPER_SOURCE = 6000
SOURCE_CLEAN_FEED_1 = 7001
SOURCE_CLEAN_FEED_2 = 7002
SOURCE_ME1_PROGRAM = 10010
SOURCE_ME1_PREVIEW = 10011

MAX_EXTERNAL_INPUTS = 40

# Fallback names, used when the switcher does not report a long name.
INTERNAL_SOURCE_NAMES: dict[int, str] = {
    SOURCE_BLACK: "Black",
    SOURCE_COLOR_BARS: "Color Bars",
    SOURCE_COLOR_1: "Color 1",
    SOURCE_COLOR_2: "Color 2",
    SOURCE_MEDIA_PLAYER_1: "Media Player 1",
    SOURCE_MEDIA_PLAYER_1_KEY: "Media Player 1 Key",
    SOURCE_MEDIA_PLAYER_2: "Media Player 2",
    SOURCE_MEDIA_PLAYER_2_KEY: "Media Player 2 Key",
    SOURCE_SUPER_SOURCE: "SuperSource",
    SOURCE_CLEAN_FEED_1: "Clean Feed 1",
    SOURCE_CLEAN_FEED_2: "Clean Feed 2",
    SOURCE_ME1_PROGRAM: "Program",
    SOURCE_ME1_PREVIEW: "Preview",
}

# Internal sources selectable on the ME1 program/preview bus.
ME_EXTRA_SOURCES: list[int] = [
    SOURCE_BLACK,
    SOURCE_COLOR_BARS,
    SOURCE_COLOR_1,
    SOURCE_COLOR_2,
    SOURCE_MEDIA_PLAYER_1,
    SOURCE_MEDIA_PLAYER_2,
    SOURCE_SUPER_SOURCE,
]

# Internal sources selectable on an AUX bus.
AUX_EXTRA_SOURCES: list[int] = [
    SOURCE_BLACK,
    SOURCE_COLOR_BARS,
    SOURCE_COLOR_1,
    SOURCE_COLOR_2,
    SOURCE_MEDIA_PLAYER_1,
    SOURCE_MEDIA_PLAYER_1_KEY,
    SOURCE_MEDIA_PLAYER_2,
    SOURCE_MEDIA_PLAYER_2_KEY,
    SOURCE_SUPER_SOURCE,
    SOURCE_CLEAN_FEED_1,
    SOURCE_CLEAN_FEED_2,
    SOURCE_ME1_PROGRAM,
    SOURCE_ME1_PREVIEW,
]

# ---------------------------------------------------------------------------
# Video modes (protocol values, as supported by PyATEMMax / firmware <= 7.5)
# ---------------------------------------------------------------------------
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
}

# Attribute names of switcher.videoMixer.config.modes flags in PyATEMMax,
# keyed by protocol video mode value.
VIDEO_MODE_FLAG_NAMES: dict[int, str] = {
    0: "f525i59_94_NTSC",
    1: "f625i_50_PAL",
    2: "f525i59_94_NTSC_16_9",
    3: "f625i_50_PAL_16_9",
    4: "f720p50",
    5: "f720p59_94",
    6: "f1080i50",
    7: "f1080i59_94",
    8: "f1080p23_98",
    9: "f1080p24",
    10: "f1080p25",
    11: "f1080p29_97",
    12: "f1080p50",
    13: "f1080p59_94",
    14: "f2160p23_98",
    15: "f2160p24",
    16: "f2160p25",
    17: "f2160p29_97",
}

# Protocol commands that should trigger an entity state update.
INTERESTING_COMMANDS: frozenset[str] = frozenset(
    {
        "PrgI",  # program input
        "PrvI",  # preview input
        "AuxS",  # aux source
        "VidM",  # video mode
        "FtbS",  # fade to black state
        "FtbP",  # fade to black properties
        "Powr",  # power status
        "InPr",  # input properties (names)
        "TrPs",  # transition position
        "TrSS",  # transition settings
        "_top",  # topology
        "_pin",  # product name / model
        "_ver",  # protocol version
        "InCm",  # initialization complete
        "Warn",  # warning text
    }
)

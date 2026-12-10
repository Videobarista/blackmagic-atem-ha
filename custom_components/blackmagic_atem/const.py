"""Constants for the Blackmagic ATEM integration."""

from __future__ import annotations

DOMAIN = "blackmagic_atem"
MANUFACTURER = "Blackmagic Design"

CONF_HOST = "host"
CONF_PORT = "port"
CONF_SECTIONS = "sections"
CONF_CAMERAS = "cameras"
CONF_MONITOR_ONLY = "monitor_only"

DEFAULT_PORT = 9910

# Sections, named after the main pages of ATEM Software Control. Media,
# audio and camera are opt-in so a big switcher does not flood Home
# Assistant with entities nobody asked for; camera control also asks which
# camera ids to add. "Monitor only" shows everything but never controls.
SECTION_SWITCHING = "switching"
SECTION_MEDIA = "media"
SECTION_AUDIO = "audio"
SECTION_CAMERA = "camera"
ALL_SECTIONS = [SECTION_SWITCHING, SECTION_MEDIA, SECTION_AUDIO, SECTION_CAMERA]
DEFAULT_SECTIONS = [SECTION_SWITCHING]
# Entity names start with their section, so the device page lists each
# section's entities together (Home Assistant sorts them by name).
SECTION_NAMES = {
    SECTION_SWITCHING: "Switching",
    SECTION_MEDIA: "Media",
    SECTION_AUDIO: "Audio",
    SECTION_CAMERA: "Camera",
}

# Reconnect back-off while a switcher is off or unreachable (seconds).
RECONNECT_MIN_DELAY = 2.0
RECONNECT_MAX_DELAY = 60.0

# Changes are collected for this long before entities are written, so a
# burst of switcher updates becomes a single state write per entity.
UPDATE_BUNDLE_DELAY = 0.05

STORAGE_VERSION = 1

# Mixer message entity state until the switcher says something.
READY_MESSAGE = "Ready"

# Fired for every message ("Warn") the switcher sends.
EVENT_MIXER_MESSAGE = f"{DOMAIN}_mixer_message"

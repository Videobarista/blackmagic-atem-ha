"""Diagnostics for the Blackmagic ATEM integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import AtemConfigEntry

TO_REDACT = {"host", "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: AtemConfigEntry
) -> dict[str, Any]:
    """Return what helps to debug a switcher: capabilities, live state, counters."""
    hub = entry.runtime_data
    state = hub.client.state
    return {
        "entry": async_redact_data(
            {"data": dict(entry.data), "options": dict(entry.options)}, TO_REDACT
        ),
        "connected": hub.connected,
        "last_error": hub.client.last_error,
        "stats": hub.client.stats,
        "capabilities": async_redact_data(hub.caps.to_dict(), TO_REDACT),
        "state": {
            "protocol_version": state.protocol_version,
            "program": state.program,
            "preview": state.preview,
            "aux": state.aux,
            "keyers_on_air": {f"{me}/{key}": on for (me, key), on in state.keyer_on_air.items()},
            "dsk_on_air": state.dsk_on_air,
            "fade_to_black": state.fade_to_black,
            "transition_style": state.transition_style,
            "transition_selection": state.transition_selection,
            "macro_running": state.macro_running,
            "power": state.power,
            "video_mode": state.video_mode,
            "streaming": state.streaming,
            "recording": state.recording,
            "last_message": hub.message,
        },
    }

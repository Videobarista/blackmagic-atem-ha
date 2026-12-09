"""Client for the Blackmagic ATEM switcher control protocol (UDP port 9910).

Written for this integration from public protocol knowledge and our own
captures; it does not depend on Home Assistant. It is kept compatible with
Python 3.9 on purpose, so the same code can be run against real switchers
outside Home Assistant during development.
"""

from __future__ import annotations

from . import commands
from .client import DEFAULT_PORT, AtemClient, AtemConnectionError, AtemError, AtemRefusedError
from .discovery import (
    AtemServiceInfo,
    async_query_service_info,
    is_atem_service,
    unique_id_from_properties,
)
from .models import (
    AUDIO_PORT_NAMES,
    CLASSIC_MIX_OPTIONS,
    DISK_STATES,
    FAIRLIGHT_MIX_OPTIONS,
    MODEL_NAMES,
    RECORDING_ERRORS,
    RECORDING_STATES,
    STREAMING_STATES,
    TRANSITION_STYLES,
    VIDEO_MODES,
    frame_rate,
    power_supply_count,
    recording_error,
    recording_state,
    streaming_error,
    streaming_state,
)
from .state import AtemState, Macro, Source, Topology, normalize_unique_id

__all__ = [
    "frame_rate",
    "AUDIO_PORT_NAMES",
    "CLASSIC_MIX_OPTIONS",
    "DEFAULT_PORT",
    "DISK_STATES",
    "FAIRLIGHT_MIX_OPTIONS",
    "RECORDING_ERRORS",
    "recording_error",
    "recording_state",
    "streaming_error",
    "streaming_state",
    "MODEL_NAMES",
    "RECORDING_STATES",
    "STREAMING_STATES",
    "TRANSITION_STYLES",
    "VIDEO_MODES",
    "AtemClient",
    "AtemConnectionError",
    "AtemError",
    "AtemRefusedError",
    "AtemServiceInfo",
    "AtemState",
    "Macro",
    "Source",
    "Topology",
    "async_query_service_info",
    "commands",
    "is_atem_service",
    "normalize_unique_id",
    "power_supply_count",
    "unique_id_from_properties",
]

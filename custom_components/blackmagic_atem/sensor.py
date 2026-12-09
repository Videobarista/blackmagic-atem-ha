"""Sensors: model, video mode, mixer message, macro, transition, streaming, recording."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfDataRate, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import (
    DISK_STATES,
    RECORDING_STATES,
    STREAMING_STATES,
    TRANSITION_STYLES,
    VIDEO_MODES,
    recording_error,
    recording_state,
    streaming_error,
    streaming_state,
)
from .const import SECTION_SWITCHING
from .entity import AtemEntity
from .hub import AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors."""
    hub = entry.runtime_data
    caps = hub.caps
    entities: list[SensorEntity] = [
        ModelSensor(hub),
        AddressSensor(hub),
        VideoModeSensor(hub),
        MixerMessageSensor(hub),
    ]
    if caps.has_streaming:
        entities.append(StreamingSensor(hub))
        entities.append(StreamBitrateSensor(hub))
        entities.append(StreamCacheSensor(hub))
    if caps.has_recording:
        entities.append(RecordingSensor(hub))
        entities.append(RecordingTimeSensor(hub))
    if SECTION_SWITCHING in hub.sections:
        entities.append(MacroRunningSensor(hub))
        for me in range(caps.mix_effects):
            entities.append(TransitionStyleSensor(hub, me))
            entities.append(NextTransitionSensor(hub, me))
    async_add_entities(entities)


class ModelSensor(AtemEntity, SensorEntity):
    """Product name as the switcher reports it (known even while it is off)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:video-switch"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "model", "Model")
        self._listen = (("identity",),)

    @property
    def available(self) -> bool:
        """The model is known from the stored snapshot, so always available."""
        return True

    @property
    def native_value(self) -> str:
        """Product name."""
        return self.hub.caps.product_name

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Protocol version and audio mixer type."""
        return {
            "protocol_version": self.hub.caps.protocol,
            "audio_mixer": self.hub.caps.audio_mixer,
        }


class VideoModeSensor(AtemEntity, SensorEntity):
    """The switcher's video standard."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:video-high-definition"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "video_mode", "Video mode")
        self._listen = (("video_mode",),)

    @property
    def native_value(self) -> str | None:
        """For example 1080p25."""
        mode = self.hub.client.state.video_mode
        return None if mode is None else VIDEO_MODES.get(mode, f"Mode {mode}")


class MixerMessageSensor(AtemEntity, SensorEntity):
    """The last remark of the switcher itself, such as "DVE unavailable".

    These are everyday events while working with a switcher, so they go to
    this entity (and the blackmagic_atem_mixer_message event) instead of the
    Home Assistant log.
    """

    _attr_icon = "mdi:message-alert-outline"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "mixer_message", "Mixer message")
        self._listen = (("message",),)

    @property
    def native_value(self) -> str:
        """The last message text; "Ready" after start-up and after reconnecting."""
        return self.hub.message

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """When it arrived and how many messages came since start."""
        received = self.hub.message_time
        return {
            "received": received.isoformat() if received else None,
            "count": self.hub.message_count,
        }


class MacroRunningSensor(AtemEntity, SensorEntity):
    """Name of the running macro, or idle."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:script-text-play-outline"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "macro_running", "Macro running")
        self._listen = (("macro_run",), ("macros",))

    @property
    def native_value(self) -> str:
        """Macro name (or its number), "idle" when none runs."""
        index = self.hub.client.state.macro_running
        if index is None:
            return "idle"
        return self.hub.caps.macros.get(index) or f"Macro {index + 1}"


class TransitionStyleSensor(AtemEntity, SensorEntity):
    """Transition style of an M/E (mix, dip, wipe, DVE, stinger)."""

    _section = SECTION_SWITCHING

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [*TRANSITION_STYLES.values(), "unknown"]
    _attr_icon = "mdi:transition"
    _attr_translation_key = "transition_style"

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_transition_style", f"ME{me + 1} Transition style")
        self._me = me
        self._listen = (("transition", me),)

    @property
    def native_value(self) -> str | None:
        """Style name."""
        style = self.hub.client.state.transition_style.get(self._me)
        return None if style is None else TRANSITION_STYLES.get(style, "unknown")


class NextTransitionSensor(AtemEntity, SensorEntity):
    """What Cut and Auto take on an M/E: background and/or keyers."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:layers-triple"

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_next_transition", f"ME{me + 1} Next transition")
        self._me = me
        self._listen = (("transition", me),)

    @property
    def native_value(self) -> str | None:
        """For example "Background", "Key 1" or "Background + Key 2"."""
        selection = self.hub.client.state.transition_selection.get(self._me)
        if selection is None:
            return None
        parts = ["Background"] if selection & 1 else []
        parts += [f"Key {bit}" for bit in range(1, 8) if selection & (1 << bit)]
        return " + ".join(parts) or "None"


class StreamingSensor(AtemEntity, SensorEntity):
    """Streaming status (models that stream)."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STREAMING_STATES
    _attr_translation_key = "streaming"
    _attr_icon = "mdi:broadcast"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "streaming", "Streaming")
        self._listen = (("streaming",),)

    @property
    def native_value(self) -> str | None:
        """Idle, connecting, streaming or stopping."""
        raw = self.hub.client.state.streaming
        return None if raw is None else streaming_state(raw)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Error, if the switcher reports one."""
        raw = self.hub.client.state.streaming
        return {} if raw is None else {"error": streaming_error(raw)}


class _StreamStatsSensor(AtemEntity, SensorEntity):
    """Encoder statistics; zero while the switcher is not streaming."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, hub: AtemHub, key: str, name: str) -> None:
        super().__init__(hub, key, name)
        self._listen = (("stream_stats",), ("streaming",))

    def _streaming(self) -> bool:
        raw = self.hub.client.state.streaming
        return raw is not None and streaming_state(raw) == "streaming"


class StreamBitrateSensor(_StreamStatsSensor):
    """Bitrate of the stream encoder."""

    _attr_device_class = SensorDeviceClass.DATA_RATE
    _attr_native_unit_of_measurement = UnitOfDataRate.BITS_PER_SECOND
    _attr_suggested_unit_of_measurement = UnitOfDataRate.MEGABITS_PER_SECOND
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:speedometer"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "stream_bitrate", "Stream bitrate")

    @property
    def native_value(self) -> int | None:
        """Bits per second."""
        if not self._streaming():
            return 0
        return self.hub.client.state.stream_bitrate


class StreamCacheSensor(_StreamStatsSensor):
    """How full the stream cache is (it fills when the connection cannot keep up)."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:tray-full"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "stream_cache", "Stream cache used")

    @property
    def native_value(self) -> int | None:
        """Percentage of the cache in use."""
        if not self._streaming():
            return 0
        return self.hub.client.state.stream_cache


class RecordingSensor(AtemEntity, SensorEntity):
    """Recording status, with the disk situation as attributes."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = RECORDING_STATES
    _attr_translation_key = "recording"
    _attr_icon = "mdi:record-rec"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "recording", "Recording")
        self._listen = (("recording",),)

    @property
    def native_value(self) -> str | None:
        """Idle, recording or stopping."""
        raw = self.hub.client.state.recording
        return None if raw is None else recording_state(raw)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Disk problem (none, no_media, media_full, media_unformatted, ...) and the disks."""
        state = self.hub.client.state
        if state.recording is None:
            return {}
        return {
            "disk_status": recording_error(state.recording),
            "disks": [
                {
                    "name": disk.name,
                    "status": [name for bit, name in DISK_STATES.items() if disk.status & bit],
                }
                for disk in state.recording_disks.values()
            ],
        }


class RecordingTimeSensor(AtemEntity, SensorEntity):
    """Recording time left on the active disk."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:timer-sand"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "recording_time_left", "Recording time left")
        self._listen = (("recording",),)

    @property
    def native_value(self) -> float | None:
        """Minutes left, unknown without a usable disk."""
        seconds = self.hub.client.state.recording_time_available
        return None if seconds is None else round(seconds / 60, 1)


class AddressSensor(AtemEntity, SensorEntity):
    """The IP address (or host name) Home Assistant uses for this switcher."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:ip-network"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "address", "IP address")

    @property
    def available(self) -> bool:
        """Known from the configuration, so always available."""
        return True

    @property
    def native_value(self) -> str:
        """Configured host."""
        return self.hub.host

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Port and the switcher's unique id."""
        return {"port": self.hub.port, "unique_id": self.hub.serial}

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
    VIDEO_MODES,
    recording_error,
    recording_state,
    streaming_error,
    streaming_state,
)
from .atem.state import PORT_EXTERNAL
from .const import SECTION_SWITCHING
from .entity import AtemEntity, MonitorSensor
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
        InputsOnAirSensor(hub),
    ]
    if caps.has_streaming:
        entities.append(StreamingSensor(hub))
        entities.append(StreamBitrateSensor(hub))
        entities.append(StreamStartedSensor(hub))
        entities.append(StreamCacheSensor(hub))
    if caps.has_recording:
        entities.append(RecordingSensor(hub))
        entities.append(RecordingTimeSensor(hub))
    if SECTION_SWITCHING in hub.sections:
        entities.append(MacroRunningSensor(hub))
    if hub.monitor_only:
        # Every select and number, shown read-only.
        from . import number, select  # noqa: PLC0415

        entities.extend(
            MonitorSensor(inner)
            for inner in [*select.build_entities(hub), *number.build_entities(hub)]
        )
    async_add_entities(entities)


class InputsOnAirSensor(AtemEntity, SensorEntity):
    """Which sources are on air (program tally), e.g. "2" or "2,5" during a mix.

    External inputs are shown by number, other sources (media players, colors,
    keys) by their short name. Comes from the switcher's own tally, so keyers,
    downstream keyers and transitions count too.
    """

    _attr_icon = "mdi:television-classic"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "inputs_on_air", "Inputs on air")
        self._listen = (("tally",), ("sources",))

    def _sources(self, bit: int) -> list[int]:
        state = self.hub.client.state
        ids = [source for source, flags in state.tally.items() if flags & bit and source != 0]
        external = sorted(
            s for s in ids if s in state.sources and state.sources[s].internal_type == PORT_EXTERNAL
        )
        return external + sorted(s for s in ids if s not in external)

    def _short(self, source: int) -> str:
        item = self.hub.client.state.sources.get(source)
        if item is not None and item.internal_type == PORT_EXTERNAL:
            return str(source)
        return item.short_name if item is not None and item.short_name else str(source)

    @property
    def native_value(self) -> str:
        """Sources on air, comma separated, or "none"."""
        on_air = self._sources(1)
        return ",".join(self._short(s) for s in on_air)[:255] or "none"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Names of the sources on air, and what is on preview."""
        preview = self._sources(2)
        return {
            "names": [self.hub.caps.label(s) for s in self._sources(1)],
            "preview": ",".join(self._short(s) for s in preview) or "none",
            "preview_names": [self.hub.caps.label(s) for s in preview],
        }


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


class StreamStartedSensor(AtemEntity, SensorEntity):
    """When the current stream went on air; dashboards show it as the stream duration."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:timer-play-outline"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "stream_started", "Streaming since")
        self._listen = (("streaming",),)

    @property
    def native_value(self) -> Any:
        """Start of the current stream, or unknown while not streaming."""
        return self.hub.stream_started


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

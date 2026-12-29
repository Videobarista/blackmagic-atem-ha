"""Sensors: model, video mode, mixer message, macro, transition, streaming, recording."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfDataRate, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import (
    DISK_STATES,
    RECORDING_STATES,
    STREAMING_STATES,
    VIDEO_MODES,
    commands,
    recording_error,
    recording_state,
    streaming_error,
    streaming_state,
)
from .atem.state import CAMERA_INT8, PORT_EXTERNAL
from .camera import (
    CAMERA_ACTIONS,
    CAMERA_VALUES,
    DETAIL_OPTIONS,
    DETAIL_PARAMETER,
    CameraValue,
    merge_values,
)
from .const import DOMAIN, SECTION_CAMERA, SECTION_SWITCHING
from .entity import DETAIL_ATTRIBUTES, AtemEntity, MonitorSensor, camera_label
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
    entities.extend(CameraSensor(hub, camera) for camera in hub.cameras)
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
        super().__init__(hub, "inputs_on_air", "Input on air")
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
        return ", ".join(self._short(s) for s in on_air)[:255] or "none"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Names of the sources on air, and what is on preview."""
        preview = self._sources(2)
        return {
            "names": [self.hub.caps.label(s) for s in self._sources(1)],
            "preview": ", ".join(self._short(s) for s in preview) or "none",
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


_VALUES = {value.key: value for value in CAMERA_VALUES}
CAMERA_STATES = ["on_air", "preview", "off_air"]


class CameraSensor(AtemEntity, SensorEntity):
    """A camera: its state is its tally (on air, preview, off air).

    Iris (f-number), focus, zoom, gain, white balance, tint, shutter, detail
    and shading are attributes, set with the set_camera and camera_action
    actions or the camera's tile features.
    """

    _section = SECTION_CAMERA
    _unrecorded_attributes = DETAIL_ATTRIBUTES

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = CAMERA_STATES
    _attr_translation_key = "camera_tally"

    def __init__(self, hub: AtemHub, camera: int) -> None:
        super().__init__(hub, f"camera{camera}", camera_label(hub, camera))
        self._camera = camera
        self._listen = (("camera", camera), ("tally",))
        hub.anchors[self.unique_id] = self

    def _reported(self, spec: CameraValue) -> tuple[int, ...] | None:
        return self.hub.client.state.cameras.get(self._camera, {}).get(
            (spec.category, spec.parameter)
        )

    def _value(self, spec: CameraValue) -> float | None:
        reported = self._reported(spec)
        if reported and len(reported) > spec.index:
            return spec.to_display(reported[spec.index])
        return None  # not reported by the switcher yet: unknown, never a guess

    @property
    def native_value(self) -> str:
        """Tally of the camera's input."""
        tally = self.hub.client.state.tally.get(self._camera, 0)
        if tally & 1:
            return "on_air"
        return "preview" if tally & 2 else "off_air"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Every camera value; values nobody set since start-up are empty."""
        attributes: dict[str, Any] = {spec.key: self._value(spec) for spec in CAMERA_VALUES}
        detail = self.hub.client.state.cameras.get(self._camera, {}).get(DETAIL_PARAMETER)
        attributes["detail"] = (
            next((name for name, code in DETAIL_OPTIONS.items() if code == detail[0]), None)
            if detail
            else None
        )
        return attributes

    async def async_set_camera(self, **values: Any) -> None:
        """Action set_camera: the given values, one command per camera parameter."""
        detail = values.pop("detail", None)
        groups: dict[tuple[int, int], list[CameraValue]] = {}
        for key in values:
            spec = _VALUES[key]
            groups.setdefault((spec.category, spec.parameter), []).append(spec)
        # A camera parameter is always sent whole. Only what the switcher reported and
        # what the caller gave goes in; anything else would change a value nobody asked
        # to change, so then nothing is sent and the caller is told what to add.
        to_send = []
        unknown: set[tuple[int, int, int]] = set()
        for specs in groups.values():
            first = specs[0]
            raw, missing = merge_values(
                self._reported(first),
                len(first.defaults),
                {spec.index: spec.to_raw(values[spec.key]) for spec in specs},
            )
            unknown |= {(first.category, first.parameter, index) for index in missing}
            to_send.append(
                commands.camera_control(
                    self._camera, first.category, first.parameter, first.kind, tuple(raw)
                )
            )
        if unknown:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="camera_values_unknown",
                translation_placeholders={
                    "values": ", ".join(
                        spec.key
                        for spec in CAMERA_VALUES
                        if (spec.category, spec.parameter, spec.index) in unknown
                    )
                },
            )
        if detail is not None:
            to_send.append(
                commands.camera_control(
                    self._camera, *DETAIL_PARAMETER, CAMERA_INT8, (DETAIL_OPTIONS[detail],)
                )
            )
        await self.hub.async_send(*to_send)

    async def async_camera_action(self, *, action: str) -> None:
        """Action camera_action: auto focus, auto iris, auto white balance, reset shading."""
        spec = next(item for item in CAMERA_ACTIONS if item.key == action)
        await self.hub.async_send(
            commands.camera_control(self._camera, spec.category, spec.parameter, spec.kind)
        )

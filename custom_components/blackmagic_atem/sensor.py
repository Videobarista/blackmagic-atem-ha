"""Sensors: model, video mode, mixer message, macro, transition, streaming, recording."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import RECORDING_STATES, STREAMING_STATES, TRANSITION_STYLES, VIDEO_MODES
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
    entities: list[SensorEntity] = [ModelSensor(hub), VideoModeSensor(hub), MixerMessageSensor(hub)]
    if caps.has_streaming:
        entities.append(StatusSensor(hub, "streaming", STREAMING_STATES))
    if caps.has_recording:
        entities.append(StatusSensor(hub, "recording", RECORDING_STATES))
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
    def native_value(self) -> str | None:
        """The last message text."""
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


class StatusSensor(AtemEntity, SensorEntity):
    """Streaming or recording status (models that have it)."""

    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, hub: AtemHub, kind: str, states: dict[int, str]) -> None:
        super().__init__(hub, kind, kind.capitalize())
        self._kind = kind
        self._states = states
        self._attr_options = [*states.values(), "unknown"]
        self._attr_translation_key = kind
        self._attr_icon = "mdi:broadcast" if kind == "streaming" else "mdi:record-rec"
        self._listen = ((kind,),)

    def _value(self) -> tuple[int, int] | None:
        value: tuple[int, int] | None = getattr(self.hub.client.state, self._kind)
        return value

    @property
    def native_value(self) -> str | None:
        """Status name."""
        value = self._value()
        return None if value is None else self._states.get(value[0], "unknown")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Raw status and error codes, for troubleshooting."""
        value = self._value()
        return {} if value is None else {"status_code": value[0], "error_code": value[1]}

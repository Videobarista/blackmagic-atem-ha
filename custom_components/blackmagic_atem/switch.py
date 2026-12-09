"""Switches: fade to black per M/E, upstream keyers and DSKs on air."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands, recording_error, recording_state, streaming_error, streaming_state
from .const import SECTION_AUDIO, SECTION_SWITCHING
from .entity import AtemEntity
from .hub import DISK_PROBLEMS, AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the switches."""
    hub = entry.runtime_data
    caps = hub.caps
    entities: list[SwitchEntity] = []
    if caps.has_streaming:
        entities.append(StreamingSwitch(hub))
    if caps.has_recording:
        entities.append(RecordingSwitch(hub))
    if SECTION_SWITCHING in hub.sections:
        for me in range(caps.mix_effects):
            entities.append(FadeToBlackSwitch(hub, me))
            entities.extend(KeyerSwitch(hub, me, keyer) for keyer in range(caps.keyers.get(me, 0)))
        entities.extend(DskSwitch(hub, dsk) for dsk in range(caps.dsks))
    if SECTION_AUDIO in hub.sections:
        for channel in hub.caps.audio:
            if channel["kind"] == "fairlight":
                entities.extend(
                    AudioProcessingSwitch(hub, channel, what)
                    for what in ("eq", "compressor", "limiter")
                )
    async_add_entities(entities)


class FadeToBlackSwitch(AtemEntity, SwitchEntity):
    """On = the M/E is (fading to) black."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:television-off"

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_fade_to_black", f"ME{me + 1} Fade to black")
        self._me = me
        self._listen = (("ftb", me),)

    @property
    def is_on(self) -> bool | None:
        """True while fully black."""
        return self.hub.client.state.fade_to_black.get(self._me)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Fade to black (only if not black already: the command toggles)."""
        if not self.is_on:
            await self.hub.async_send(commands.fade_to_black(self._me))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Fade back up."""
        if self.is_on:
            await self.hub.async_send(commands.fade_to_black(self._me))


class KeyerSwitch(AtemEntity, SwitchEntity):
    """An upstream keyer on air."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:layers"

    def __init__(self, hub: AtemHub, me: int, keyer: int) -> None:
        super().__init__(hub, f"me{me + 1}_key{keyer + 1}", f"ME{me + 1} Key {keyer + 1}")
        self._me = me
        self._keyer = keyer
        self._listen = (("keyer", me, keyer),)

    @property
    def is_on(self) -> bool | None:
        """True while on air."""
        return self.hub.client.state.keyer_on_air.get((self._me, self._keyer))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Put the keyer on air (the switcher may refuse; see the mixer message)."""
        await self.hub.async_send(commands.keyer_on_air(self._me, self._keyer, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Take the keyer off air."""
        await self.hub.async_send(commands.keyer_on_air(self._me, self._keyer, False))


class DskSwitch(AtemEntity, SwitchEntity):
    """A downstream keyer on air."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:layers-outline"

    def __init__(self, hub: AtemHub, dsk: int) -> None:
        super().__init__(hub, f"dsk{dsk + 1}", f"DSK {dsk + 1}")
        self._dsk = dsk
        self._listen = (("dsk", dsk),)

    @property
    def is_on(self) -> bool | None:
        """True while on air."""
        return self.hub.client.state.dsk_on_air.get(self._dsk)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Put the DSK on air."""
        await self.hub.async_send(commands.dsk_on_air(self._dsk, True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Take the DSK off air."""
        await self.hub.async_send(commands.dsk_on_air(self._dsk, False))


class StreamingSwitch(AtemEntity, SwitchEntity):
    """Start or stop streaming (On Air), with the stream settings stored in the switcher."""

    _attr_icon = "mdi:broadcast"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "streaming_switch", "On air (streaming)")
        self._listen = (("streaming",),)

    @property
    def is_on(self) -> bool | None:
        """True while connecting or streaming."""
        raw = self.hub.client.state.streaming
        return None if raw is None else streaming_state(raw) in ("connecting", "streaming")

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start streaming; say so in the mixer message when the switcher does not start."""
        await self.hub.async_send(commands.streaming(True))
        await _check_started(self.hub, lambda: self.is_on, "Streaming did not start", self._why)

    def _why(self) -> str | None:
        raw = self.hub.client.state.streaming
        error = None if raw is None else streaming_error(raw)
        return None if error is None else error.replace("_", " ")

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop streaming."""
        await self.hub.async_send(commands.streaming(False))


class RecordingSwitch(AtemEntity, SwitchEntity):
    """Start or stop recording to the switcher's disk."""

    _attr_icon = "mdi:record-rec"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "recording_switch", "Record")
        self._listen = (("recording",),)

    @property
    def is_on(self) -> bool | None:
        """True while recording."""
        raw = self.hub.client.state.recording
        return None if raw is None else recording_state(raw) == "recording"

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start recording; without a usable disk, say why in the mixer message."""
        raw = self.hub.client.state.recording
        problem = None if raw is None else recording_error(raw)
        if problem not in (None, "none"):
            self.hub.async_post_message(f"Cannot record: {DISK_PROBLEMS.get(problem, problem)}")
            return
        await self.hub.async_send(commands.recording(True))
        await _check_started(self.hub, lambda: self.is_on, "Recording did not start", lambda: None)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop recording."""
        await self.hub.async_send(commands.recording(False))


class AudioProcessingSwitch(AtemEntity, SwitchEntity):
    """EQ, compressor or limiter of a Fairlight channel on or off."""

    _section = SECTION_AUDIO

    _NAMES = {"eq": "EQ", "compressor": "Compressor", "limiter": "Limiter"}
    _ICONS = {
        "eq": "mdi:equalizer",
        "compressor": "mdi:arrow-collapse-vertical",
        "limiter": "mdi:format-vertical-align-top",
    }

    def __init__(self, hub: AtemHub, channel: dict[str, Any], what: str) -> None:
        super().__init__(
            hub, f"{channel['key']}_{what}", f"Audio {channel['label']} {self._NAMES[what]}"
        )
        self._what = what
        self._index = channel["index"]
        self._source = channel["source"]
        self._attr_icon = self._ICONS[what]
        self._listen = (("audio", self._index, self._source),)

    @property
    def is_on(self) -> bool | None:
        """True when the processing is on."""
        state = self.hub.client.state
        key = (self._index, self._source)
        if self._what == "eq":
            source = state.fairlight_sources.get(key)
            return None if source is None else source.eq_enabled
        return state.fairlight_dynamics.get(key, {}).get(self._what)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch it on."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch it off."""
        await self._set(False)

    async def _set(self, on: bool) -> None:
        if self._what == "eq":
            command = commands.fairlight_source(self._index, self._source, eq=on)
        else:
            command = commands.fairlight_dynamics(self._index, self._source, self._what, on)
        await self.hub.async_send(command)


# How long the switcher gets to confirm a start before we say it did not.
START_TIMEOUT = 3.0


async def _check_started(hub: AtemHub, started: Any, message: str, why: Any) -> None:
    """Post a mixer message when a start command has no effect (the switcher stays silent).

    Nothing is added when another remark (from the switcher or the hub) came in meanwhile.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + START_TIMEOUT
    count = hub.message_count
    while loop.time() < deadline:
        if started() or not hub.connected:
            return
        await asyncio.sleep(0.1)
    if hub.message_count != count:
        return
    reason = why()
    hub.async_post_message(f"{message}: {reason}" if reason else message)

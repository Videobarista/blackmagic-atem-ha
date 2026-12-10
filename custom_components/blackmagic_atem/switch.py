"""Switches: fade to black per M/E, upstream keyers and DSKs on air."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands, recording_error, recording_state, streaming_error, streaming_state
from .const import SECTION_SWITCHING
from .entity import AtemEntity, rate_duration
from .hub import DISK_PROBLEMS, AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the switches (fade to black and keyers as binary sensors in monitor-only mode)."""
    hub = entry.runtime_data
    if hub.monitor_only:
        return
    entities: list[SwitchEntity] = []
    if hub.caps.has_streaming:
        entities.append(StreamingSwitch(hub))
    if hub.caps.has_recording:
        entities.append(RecordingSwitch(hub))
    entities.extend(build_entities(hub))
    async_add_entities(entities)


def build_entities(hub: AtemHub) -> list[SwitchEntity]:
    """Fade to black, keyers and DSKs (also used in monitor-only mode)."""
    caps = hub.caps
    entities: list[SwitchEntity] = []
    if SECTION_SWITCHING in hub.sections:
        for me in range(caps.mix_effects):
            entities.append(FadeToBlackSwitch(hub, me))
            entities.extend(KeyerSwitch(hub, me, keyer) for keyer in range(caps.keyers.get(me, 0)))
        entities.extend(DskSwitch(hub, dsk) for dsk in range(caps.dsks))
    return entities


class FadeToBlackSwitch(AtemEntity, SwitchEntity):
    """On = the M/E is (fading to) black."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:television-off"

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_fade_to_black", f"ME{me + 1} Fade to black")
        self._me = me
        self._listen = (("ftb", me), ("video_mode",))
        hub.anchors[self.unique_id] = self

    @property
    def is_on(self) -> bool | None:
        """True while fully black."""
        return self.hub.client.state.fade_to_black.get(self._me)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Fade to black rate (frames and seconds:frames)."""
        state = self.hub.client.state
        rate = state.fade_to_black_rate.get(self._me)
        return {"rate": rate, "duration": rate_duration(rate, state.video_mode)}

    async def async_set_rates(
        self, *, transition_rate: int | None = None, fade_to_black_rate: int | None = None
    ) -> None:
        """Action set_rates on the fade to black switch: same as on the transition style."""
        style_select = self.hub.anchors.get(f"{self.hub.uid}_me{self._me + 1}_style")
        if transition_rate is not None and style_select is not None:
            await style_select.async_set_rates(transition_rate=transition_rate)
        if fade_to_black_rate is not None:
            await self.hub.async_send(commands.fade_to_black_rate(self._me, fade_to_black_rate))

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

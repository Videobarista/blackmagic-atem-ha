"""Source selection: M/E program and preview, aux outputs, multiview windows.

Every output is its own entity with a dropdown of the sources the switcher
allows on that output, so one source can feed many outputs (a matrix).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import CLASSIC_MIX_OPTIONS, FAIRLIGHT_MIX_OPTIONS, TRANSITION_STYLES, commands
from .const import DOMAIN, SECTION_AUDIO, SECTION_MEDIA, SECTION_SWITCHING
from .entity import AtemEntity, channel_label, number, rate_duration, section_name
from .hub import AtemHub

PARALLEL_UPDATES = 0

# Styles with a settable rate: mix, dip, wipe, DVE (a stinger runs its clip).
_RATE_STYLES = (0, 1, 2, 3)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the selects (as sensors in monitor-only mode)."""
    hub = entry.runtime_data
    if not hub.monitor_only:
        async_add_entities(build_entities(hub))


def build_entities(hub: AtemHub) -> list[SelectEntity]:
    """The selects of this switcher (also used in monitor-only mode)."""
    caps = hub.caps
    entities: list[SelectEntity] = []
    if SECTION_SWITCHING in hub.sections:
        for me in range(caps.mix_effects):
            entities.append(MeSourceSelect(hub, me, "program"))
            entities.append(MeSourceSelect(hub, me, "preview"))
            entities.append(TransitionStyleSelect(hub, me))
        entities.extend(AuxSelect(hub, aux) for aux in range(caps.aux_outputs))
        for multiviewer in range(caps.multiviewers):
            entities.extend(
                MultiviewSelect(hub, multiviewer, window)
                for window in range(caps.multiview_windows)
            )
    if SECTION_AUDIO in hub.sections:
        entities.extend(AudioMixSelect(hub, channel) for channel in caps.audio)
    if SECTION_MEDIA in hub.sections:
        entities.extend(MediaPlayerSelect(hub, player) for player in range(caps.media_players))
    return entities


class AtemSourceSelect(AtemEntity, SelectEntity):
    """A dropdown of sources for one output."""

    _section = SECTION_SWITCHING

    def _source_ids(self) -> list[int]:
        raise NotImplementedError

    def _current(self) -> int | None:
        raise NotImplementedError

    def _command(self, source: int) -> bytes:
        raise NotImplementedError

    def _mapping(self) -> dict[str, int]:
        caps = self.hub.caps
        return {caps.label(source): source for source in self._source_ids()}

    @property
    def options(self) -> list[str]:
        """Labels of the allowed sources, in the switcher's id order."""
        return list(self._mapping())

    @property
    def current_option(self) -> str | None:
        """Label of the source that is on this output now."""
        current = self._current()
        if current is None:
            return None
        label = self.hub.caps.label(current)
        return label if label in self._mapping() else None

    async def async_select_option(self, option: str) -> None:
        """Route the chosen source; the switcher's echo updates the state."""
        await self.hub.async_send(self._command(self._mapping()[option]))


class MeSourceSelect(AtemSourceSelect):
    """Program or preview bus of an M/E."""

    def __init__(self, hub: AtemHub, me: int, bus: str) -> None:
        super().__init__(hub, f"me{me + 1}_{bus}", f"ME{me + 1} {bus.capitalize()}")
        self._me = me
        self._bus = bus
        self._listen = ((bus, me), ("sources",))
        self._attr_icon = "mdi:television-play" if bus == "program" else "mdi:television-guide"

    def _source_ids(self) -> list[int]:
        return self.hub.caps.me_sources.get(self._me, [])

    def _current(self) -> int | None:
        return getattr(self.hub.client.state, self._bus).get(self._me)

    def _command(self, source: int) -> bytes:
        if self._bus == "program":
            return commands.program_input(self._me, source)
        return commands.preview_input(self._me, source)


class AuxSelect(AtemSourceSelect):
    """An aux output."""

    _attr_icon = "mdi:video-input-component"

    def __init__(self, hub: AtemHub, aux: int) -> None:
        super().__init__(hub, f"aux{aux + 1}", f"AUX {number(aux)}")
        self._aux = aux
        self._listen = (("aux", aux), ("sources",))

    def _source_ids(self) -> list[int]:
        return self.hub.caps.aux_sources.get(self._aux, [])

    def _current(self) -> int | None:
        return self.hub.client.state.aux.get(self._aux)

    def _command(self, source: int) -> bytes:
        return commands.aux_source(self._aux, source)


class MultiviewSelect(AtemSourceSelect):
    """A multiview window (disabled by default: many of them, rarely needed)."""

    _attr_icon = "mdi:view-grid"
    _attr_entity_registry_enabled_default = False

    def __init__(self, hub: AtemHub, multiviewer: int, window: int) -> None:
        super().__init__(
            hub,
            f"mv{multiviewer + 1}_window{window + 1}",
            f"Multiview {multiviewer + 1} Window {number(window)}",
        )
        self._key: tuple[Any, ...] = (multiviewer, window)
        self._multiviewer = multiviewer
        self._window = window
        self._listen = (("multiview", multiviewer, window), ("sources",))

    def _source_ids(self) -> list[int]:
        return self.hub.caps.multiview_sources

    def _current(self) -> int | None:
        return self.hub.client.state.multiview.get(self._key)

    def _command(self, source: int) -> bytes:
        return commands.multiview_source(self._multiviewer, self._window, source)


class AudioMixSelect(AtemEntity, SelectEntity):
    """Audio channel off, on or audio follow video (AFV)."""

    _section = SECTION_AUDIO

    _attr_icon = "mdi:volume-source"
    _attr_translation_key = "audio_mix"

    def __init__(self, hub: AtemHub, channel: dict[str, Any]) -> None:
        super().__init__(hub, channel["key"], f"Audio {channel['label']} AFV")
        self._channel_key = channel["key"]
        self._kind = channel["kind"]
        self._index = channel["index"]
        self._source = channel["source"]
        self._attr_options = list(channel["options"])
        names = (("sources",), ("audio_inputs",))
        if self._kind == "classic":
            self._listen = (("audio", self._index), *names)
        else:
            self._listen = (("audio", self._index, self._source), *names)

    @property
    def name(self) -> str:
        """'Audio <input name> AFV', following renames on the switcher."""
        label = channel_label(self.hub, self._channel_key)
        return section_name(SECTION_AUDIO, f"Audio {label} AFV")

    @property
    def current_option(self) -> str | None:
        """Off, on or afv."""
        state = self.hub.client.state
        if self._kind == "classic":
            audio = state.classic_audio.get(self._index)
            value = None if audio is None else CLASSIC_MIX_OPTIONS.get(audio.mix_option or 0)
        else:
            source = state.fairlight_sources.get((self._index, self._source))
            value = None if source is None else FAIRLIGHT_MIX_OPTIONS.get(source.mix_option)
        return value if value in self.options else None

    async def async_select_option(self, option: str) -> None:
        """Set the mix option."""
        if self._kind == "classic":
            code = next(k for k, v in CLASSIC_MIX_OPTIONS.items() if v == option)
            await self.hub.async_send(commands.classic_audio_mix_option(self._index, code))
        else:
            code = next(k for k, v in FAIRLIGHT_MIX_OPTIONS.items() if v == option)
            await self.hub.async_send(
                commands.fairlight_mix_option(self._index, self._source, code)
            )


class MediaPlayerSelect(AtemEntity, SelectEntity):
    """What a media player holds: a still or a clip from the media pool."""

    _section = SECTION_MEDIA

    _attr_icon = "mdi:image-multiple"

    def __init__(self, hub: AtemHub, player: int) -> None:
        super().__init__(hub, f"media_player{player + 1}", f"Media player {player + 1}")
        self._player = player
        self._listen = (("media_player", player), ("media_pool",))

    def _mapping(self) -> dict[str, tuple[int, int]]:
        caps = self.hub.caps
        mapping = {
            f"Still {index + 1:02d} {name}": (1, index) for index, name in caps.stills.items()
        }
        mapping.update(
            {f"Clip {index + 1} {name}": (2, index) for index, name in caps.clips.items()}
        )
        return mapping

    @property
    def options(self) -> list[str]:
        """The stills and clips in the media pool."""
        return list(self._mapping())

    @property
    def current_option(self) -> str | None:
        """The still or clip that is loaded."""
        loaded = self.hub.client.state.media_players.get(self._player)
        if loaded is None:
            return None
        wanted = (1, loaded[1]) if loaded[0] == 1 else (2, loaded[2])
        return next((label for label, item in self._mapping().items() if item == wanted), None)

    async def async_select_option(self, option: str) -> None:
        """Load the still or clip."""
        kind, index = self._mapping()[option]
        if kind == 1:
            await self.hub.async_send(commands.media_player_still(self._player, index))
        else:
            await self.hub.async_send(commands.media_player_clip(self._player, index))


class TransitionStyleSelect(AtemEntity, SelectEntity):
    """Transition style of an M/E: the styles this switcher has (mix, dip, wipe, DVE, stinger)."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:transition"
    _attr_translation_key = "transition_style"

    def __init__(self, hub: AtemHub, me: int) -> None:
        # New key: the sensor of earlier versions is removed, not reused.
        super().__init__(hub, f"me{me + 1}_style", f"ME{me + 1} Transition style")
        self._me = me
        self._listen = (("transition", me), ("video_mode",))
        self._attr_options = [TRANSITION_STYLES[style] for style in hub.caps.transition_styles]
        hub.anchors[self.unique_id] = self

    @property
    def current_option(self) -> str | None:
        """The selected style."""
        style = self.hub.client.state.transition_style.get(self._me)
        name = None if style is None else TRANSITION_STYLES.get(style)
        return name if name in self.options else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Rate of the selected style (frames and seconds:frames), and what Cut/Auto take."""
        state = self.hub.client.state
        style = state.transition_style.get(self._me)
        rate = state.transition_rates.get((self._me, style)) if style in _RATE_STYLES else None
        selection = state.transition_selection.get(self._me)
        next_transition = None
        if selection is not None:
            parts = ["Background"] if selection & 1 else []
            parts += [f"Key {bit}" for bit in range(1, 8) if selection & (1 << bit)]
            next_transition = " + ".join(parts) or "None"
        return {
            "rate": rate,
            "duration": rate_duration(rate, state.video_mode),
            "next_transition": next_transition,
        }

    async def async_set_rates(
        self, *, transition_rate: int | None = None, fade_to_black_rate: int | None = None
    ) -> None:
        """Action set_rates: the rate of the selected style and/or the fade to black rate."""
        to_send = []
        if transition_rate is not None:
            style = self.hub.client.state.transition_style.get(self._me)
            if style not in _RATE_STYLES:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="not_supported",
                    translation_placeholders={"what": "a rate for this transition style"},
                )
            to_send.append(commands.transition_rate(self._me, style, transition_rate))
        if fade_to_black_rate is not None:
            to_send.append(commands.fade_to_black_rate(self._me, fade_to_black_rate))
        await self.hub.async_send(*to_send)

    async def async_select_option(self, option: str) -> None:
        """Select the style (Cut and Auto then use it)."""
        style = next(code for code, name in TRANSITION_STYLES.items() if name == option)
        await self.hub.async_send(commands.transition_style(self._me, style))

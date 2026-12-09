"""Source selection: M/E program and preview, aux outputs, multiview windows.

Every output is its own entity with a dropdown of the sources the switcher
allows on that output, so one source can feed many outputs (a matrix).
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands
from .const import SECTION_SWITCHING
from .entity import AtemEntity, number
from .hub import AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the source selects."""
    hub = entry.runtime_data
    if SECTION_SWITCHING not in hub.sections:
        return
    caps = hub.caps
    entities: list[SelectEntity] = []
    for me in range(caps.mix_effects):
        entities.append(MeSourceSelect(hub, me, "program"))
        entities.append(MeSourceSelect(hub, me, "preview"))
    entities.extend(AuxSelect(hub, aux) for aux in range(caps.aux_outputs))
    for multiviewer in range(caps.multiviewers):
        entities.extend(
            MultiviewSelect(hub, multiviewer, window) for window in range(caps.multiview_windows)
        )
    async_add_entities(entities)


class AtemSourceSelect(AtemEntity, SelectEntity):
    """A dropdown of sources for one output."""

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

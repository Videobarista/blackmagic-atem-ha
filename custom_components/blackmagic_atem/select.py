"""Select entities: program/preview bus, AUX routing and video format."""
from __future__ import annotations

import logging

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import AtemEntity
from .hub import AtemHub

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up select entities."""
    hub: AtemHub = hass.data[DOMAIN][entry.entry_id]

    entities: list[SelectEntity] = [
        AtemProgramSelect(hub),
        AtemPreviewSelect(hub),
        AtemVideoModeSelect(hub),
    ]
    entities.extend(AtemAuxSelect(hub, aux) for aux in range(hub.num_aux))

    async_add_entities(entities)


class AtemSourceSelectBase(AtemEntity, SelectEntity):
    """Base for source selection entities."""

    def _sources(self) -> list[int]:
        raise NotImplementedError

    def _current_source(self) -> int | None:
        raise NotImplementedError

    def _set_source(self, source: int) -> None:
        raise NotImplementedError

    @property
    def options(self) -> list[str]:
        return list(self._hub.source_options(self._sources()))

    @property
    def current_option(self) -> str | None:
        current = self._current_source()
        if current is None:
            return None
        for label, source in self._hub.source_options(self._sources()).items():
            if source == current:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        source = self._hub.source_options(self._sources()).get(option)
        if source is None:
            _LOGGER.warning("Unknown source option: %s", option)
            return
        await self.hass.async_add_executor_job(self._set_source, source)


class AtemProgramSelect(AtemSourceSelectBase):
    """Which source is on the ME1 program bus."""

    _attr_icon = "mdi:television-classic"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Program"
        self._attr_unique_id = f"{hub.entry_id}_program"

    def _sources(self) -> list[int]:
        return self._hub.me_sources()

    def _current_source(self) -> int | None:
        return self._hub.program_source

    def _set_source(self, source: int) -> None:
        self._hub.set_program(source)


class AtemPreviewSelect(AtemSourceSelectBase):
    """Which source is on the ME1 preview bus."""

    _attr_icon = "mdi:television-guide"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Preview"
        self._attr_unique_id = f"{hub.entry_id}_preview"

    def _sources(self) -> list[int]:
        return self._hub.me_sources()

    def _current_source(self) -> int | None:
        return self._hub.preview_source

    def _set_source(self, source: int) -> None:
        self._hub.set_preview(source)


class AtemAuxSelect(AtemSourceSelectBase):
    """Which source is routed to an AUX output."""

    _attr_icon = "mdi:video-switch-outline"

    def __init__(self, hub: AtemHub, aux_index: int) -> None:
        super().__init__(hub)
        self._aux_index = aux_index
        self._attr_name = f"AUX {aux_index + 1}"
        self._attr_unique_id = f"{hub.entry_id}_aux{aux_index + 1}"

    def _sources(self) -> list[int]:
        return self._hub.aux_sources()

    def _current_source(self) -> int | None:
        return self._hub.aux_source(self._aux_index)

    def _set_source(self, source: int) -> None:
        self._hub.set_aux(self._aux_index, source)


class AtemVideoModeSelect(AtemEntity, SelectEntity):
    """Video format of the switcher.

    Changing this on a running production is disruptive, hence the
    config entity category: it lives with the device settings, not
    between the daily controls.
    """

    _attr_icon = "mdi:video-input-component"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Video format"
        self._attr_unique_id = f"{hub.entry_id}_video_mode"

    @property
    def options(self) -> list[str]:
        return list(self._hub.supported_video_modes())

    @property
    def current_option(self) -> str | None:
        current = self._hub.video_mode
        if current is None:
            return None
        for label, value in self._hub.supported_video_modes().items():
            if value == current:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        mode = self._hub.supported_video_modes().get(option)
        if mode is None:
            _LOGGER.warning("Unknown video mode option: %s", option)
            return
        await self.hass.async_add_executor_job(self._hub.set_video_mode, mode)

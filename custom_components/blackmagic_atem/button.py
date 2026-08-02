"""Button entities: Cut and Auto transition on ME1."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import AtemEntity
from .hub import AtemHub


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up button entities."""
    hub: AtemHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([AtemCutButton(hub), AtemAutoButton(hub)])


class AtemCutButton(AtemEntity, ButtonEntity):
    """Hard cut between program and preview."""

    _attr_icon = "mdi:content-cut"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Cut"
        self._attr_unique_id = f"{hub.entry_id}_cut"

    async def async_press(self) -> None:
        await self.hass.async_add_executor_job(self._hub.cut)


class AtemAutoButton(AtemEntity, ButtonEntity):
    """Auto transition between program and preview."""

    _attr_icon = "mdi:transition"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Auto"
        self._attr_unique_id = f"{hub.entry_id}_auto"

    async def async_press(self) -> None:
        await self.hass.async_add_executor_job(self._hub.auto)

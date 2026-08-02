"""Switch entity: Fade to Black on ME1."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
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
    """Set up switch entities."""
    hub: AtemHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([AtemFadeToBlackSwitch(hub)])


class AtemFadeToBlackSwitch(AtemEntity, SwitchEntity):
    """Fade to Black: on = output is (fading to) black."""

    _attr_icon = "mdi:television-off"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Fade to black"
        self._attr_unique_id = f"{hub.entry_id}_ftb"

    @property
    def is_on(self) -> bool:
        return self._hub.ftb_active

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self.is_on:
            await self.hass.async_add_executor_job(self._hub.toggle_ftb)

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self.is_on:
            await self.hass.async_add_executor_job(self._hub.toggle_ftb)

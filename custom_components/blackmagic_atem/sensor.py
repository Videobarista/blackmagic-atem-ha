"""Diagnostic sensors for the Blackmagic ATEM integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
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
    """Set up sensor entities."""
    hub: AtemHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([AtemModelSensor(hub)])


class AtemModelSensor(AtemEntity, SensorEntity):
    """Reports the switcher model, with some extra details."""

    _attr_icon = "mdi:video-switch"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Model"
        self._attr_unique_id = f"{hub.entry_id}_model"

    @property
    def native_value(self) -> str:
        return self._hub.model

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "protocol_version": self._hub.protocol_version,
            "aux_busses": self._hub.num_aux,
            "inputs": len(self._hub.external_inputs()),
        }

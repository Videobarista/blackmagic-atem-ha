"""Base entity for the Blackmagic ATEM integration."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.entity import Entity

from .hub import AtemHub


def number(value: int, width: int = 2) -> str:
    """1-based, zero-padded number for names that sort well (AUX 01, Macro 001)."""
    return str(value + 1).zfill(width)


class AtemEntity(Entity):
    """Pushed by the hub; available while the switcher is connected."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # Hub change keys this entity listens to (the connection is always added).
    _listen: tuple[tuple[Any, ...], ...] = ()
    # Section (sub-device) the entity belongs to; None = the switcher itself.
    _section: str | None = None

    def __init__(self, hub: AtemHub, key: str, name: str) -> None:
        self.hub = hub
        self._attr_unique_id = f"{hub.uid}_{key}"
        self._attr_name = name
        self._attr_device_info = hub.device_info(self._section)

    @property
    def available(self) -> bool:
        """Entities follow the session; the switcher being off is a normal state."""
        return self.hub.connected

    async def async_added_to_hass(self) -> None:
        """Subscribe to the hub's bundled change notifications."""
        self.async_on_remove(self.hub.async_add_listener(self._listen, self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

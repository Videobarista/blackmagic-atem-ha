"""Base entity for the Blackmagic ATEM integration."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.entity import Entity

from .const import SECTION_NAMES
from .hub import AtemHub


def section_name(section: str | None, name: str) -> str:
    """Prefix a name with its section ("Switching ME1 Program") unless it already starts so."""
    if section is None:
        return name
    prefix = SECTION_NAMES[section]
    return name if name.lower().startswith(prefix.lower()) else f"{prefix} {name}"


def number(value: int, width: int = 2) -> str:
    """1-based, zero-padded number for names that sort well (AUX 01, Macro 001)."""
    return str(value + 1).zfill(width)


def camera_label(hub: AtemHub, camera: int) -> str:
    """'Camera 1', or 'Camera 01' when there are ten or more, so names sort well."""
    width = len(str(max(hub.cameras, default=camera)))
    return f"Camera {str(camera).zfill(width)}"


class AtemEntity(Entity):
    """Pushed by the hub; available while the switcher is connected."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # Hub change keys this entity listens to (the connection is always added).
    _listen: tuple[tuple[Any, ...], ...] = ()
    # Section the entity belongs to; its name then starts with the section name,
    # so the device page lists a section's entities together.
    _section: str | None = None

    def __init__(self, hub: AtemHub, key: str, name: str) -> None:
        self.hub = hub
        self._attr_unique_id = f"{hub.uid}_{key}"
        hub.created_unique_ids.add(self._attr_unique_id)
        self._attr_name = section_name(self._section, name)
        self._attr_device_info = hub.device_info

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

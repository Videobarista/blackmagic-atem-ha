"""The Blackmagic ATEM Switcher integration."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import DOMAIN
from .hub import AtemHub

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Blackmagic ATEM from a config entry."""
    host: str = entry.data[CONF_HOST]
    hub = AtemHub(hass, host, entry.entry_id, entry.title)

    await hub.async_connect()
    if not await hub.async_wait_connected():
        await hub.async_disconnect()
        raise ConfigEntryNotReady(f"Timeout connecting to ATEM switcher at {host}")

    _LOGGER.debug(
        "Connected to %s (%s): %d AUX busses", host, hub.model, hub.num_aux
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hub: AtemHub = hass.data[DOMAIN].pop(entry.entry_id)
        await hub.async_disconnect()
    return unload_ok

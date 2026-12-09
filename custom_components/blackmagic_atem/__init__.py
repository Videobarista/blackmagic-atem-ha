"""The Blackmagic ATEM integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_VERSION
from .hub import AtemHub

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type AtemConfigEntry = ConfigEntry[AtemHub]


async def async_setup_entry(hass: HomeAssistant, entry: AtemConfigEntry) -> bool:
    """Set up a switcher from a config entry."""
    hub = AtemHub(hass, entry)
    # Does not fail for a switcher that is switched off: the stored snapshot
    # creates the entities (unavailable) and the hub reconnects in the
    # background. Only a switcher that was never reached raises here.
    await hub.async_setup()
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    hub.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AtemConfigEntry) -> bool:
    """Unload a config entry and close the session."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def _async_options_updated(hass: HomeAssistant, entry: AtemConfigEntry) -> None:
    """Sections changed: rebuild the entities."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: AtemConfigEntry) -> None:
    """Delete the stored capabilities together with the entry."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()

"""The Blackmagic ATEM integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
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
    _remove_unused_section_devices(hass, entry, hub)
    hub.async_start()
    return True


def _remove_unused_section_devices(
    hass: HomeAssistant, entry: AtemConfigEntry, hub: AtemHub
) -> None:
    """A section switched off in the options takes its sub-device and entities with it."""
    registry = dr.async_get(hass)
    wanted = {(DOMAIN, hub.uid)} | {(DOMAIN, f"{hub.uid}_{section}") for section in hub.sections}
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if not device.identifiers & wanted:
            registry.async_update_device(device.id, remove_config_entry_id=entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AtemConfigEntry) -> bool:
    """Unload a config entry and close the session."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AtemConfigEntry) -> None:
    """Delete the stored capabilities together with the entry."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()

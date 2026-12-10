"""The Blackmagic ATEM integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import DOMAIN, STORAGE_VERSION
from .hub import AtemHub
from .services import async_register_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

type AtemConfigEntry = ConfigEntry[AtemHub]


FRONTEND_URL = f"/{DOMAIN}/atem-features.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and the tile features once for the integration."""
    async_register_services(hass)
    await async_register_frontend(hass)
    return True


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled tile features and load them on every dashboard.

    Home Assistant's own web server serves the file; nothing else is opened.
    """
    if hass.http is None or "frontend" not in hass.config.components:
        return
    from homeassistant.components.frontend import add_extra_js_url  # noqa: PLC0415
    from homeassistant.components.http import StaticPathConfig  # noqa: PLC0415

    path = Path(__file__).parent / "frontend" / "atem-features.js"
    await hass.http.async_register_static_paths([StaticPathConfig(FRONTEND_URL, str(path), True)])
    # The version in the URL makes browsers fetch the new file after an update.
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url(hass, f"{FRONTEND_URL}?v={version}")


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
    _remove_stale_entities(hass, entry, hub)
    hub.async_start()
    return True


def _remove_stale_entities(hass: HomeAssistant, entry: AtemConfigEntry, hub: AtemHub) -> None:
    """Entities of a section that was switched off (or a deleted macro) leave the registry."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (entity.domain, entity.unique_id) not in hub.created_unique_ids:
            registry.async_remove(entity.entity_id)


def _remove_unused_section_devices(
    hass: HomeAssistant, entry: AtemConfigEntry, hub: AtemHub
) -> None:
    """Remove the per-section sub-devices of v0.2.1: everything lives on one device again.

    Runs after the platforms are set up, so the entities have already moved to
    the switcher's own device and only empty sub-devices are removed.
    """
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if (DOMAIN, hub.uid) not in device.identifiers:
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

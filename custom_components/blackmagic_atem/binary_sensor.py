"""Binary sensors: connection, transition and power status."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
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
    """Set up binary sensor entities."""
    hub: AtemHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            AtemConnectionSensor(hub),
            AtemInTransitionSensor(hub),
            AtemPowerMainSensor(hub),
            AtemPowerBackupSensor(hub),
        ]
    )


class AtemConnectionSensor(AtemEntity, BinarySensorEntity):
    """Whether HA is connected to the switcher."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Connection"
        self._attr_unique_id = f"{hub.entry_id}_connection"

    @property
    def available(self) -> bool:
        # This sensor must stay available to report the disconnect itself.
        return True

    @property
    def is_on(self) -> bool:
        return self._hub.connected


class AtemInTransitionSensor(AtemEntity, BinarySensorEntity):
    """Whether ME1 is currently in a transition."""

    _attr_icon = "mdi:transition"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "In transition"
        self._attr_unique_id = f"{hub.entry_id}_in_transition"

    @property
    def is_on(self) -> bool:
        return self._hub.in_transition


class AtemPowerMainSensor(AtemEntity, BinarySensorEntity):
    """Main power supply status."""

    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Main power"
        self._attr_unique_id = f"{hub.entry_id}_power_main"

    @property
    def is_on(self) -> bool:
        return self._hub.power_main


class AtemPowerBackupSensor(AtemEntity, BinarySensorEntity):
    """Backup power supply status (models with dual PSU).

    Disabled by default: most (smaller) models have no backup PSU.
    """

    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub)
        self._attr_name = "Backup power"
        self._attr_unique_id = f"{hub.entry_id}_power_backup"

    @property
    def is_on(self) -> bool:
        return self._hub.power_backup

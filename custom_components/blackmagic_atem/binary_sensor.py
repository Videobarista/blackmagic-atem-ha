"""Binary sensors: connection, power supplies, transition running."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .const import SECTION_SWITCHING
from .entity import AtemEntity, MonitorBinarySensor
from .hub import AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the binary sensors."""
    hub = entry.runtime_data
    caps = hub.caps
    entities: list[BinarySensorEntity] = [ConnectionSensor(hub)]
    entities.extend(
        PowerSupplySensor(hub, n, caps.power_supplies) for n in range(caps.power_supplies)
    )
    if SECTION_SWITCHING in hub.sections:
        entities.extend(InTransitionSensor(hub, me) for me in range(caps.mix_effects))
    if hub.monitor_only:
        # Fade to black, keyers and DSKs, shown read-only.
        from . import switch  # noqa: PLC0415

        entities.extend(MonitorBinarySensor(inner) for inner in switch.build_entities(hub))
    async_add_entities(entities)


class ConnectionSensor(AtemEntity, BinarySensorEntity):
    """Whether the session with the switcher is up (always available)."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "connection", "connection")

    @property
    def available(self) -> bool:
        """Always available: off means the switcher is not reachable."""
        return True

    @property
    def is_on(self) -> bool:
        """True while connected."""
        return self.hub.connected


class PowerSupplySensor(AtemEntity, BinarySensorEntity):
    """Power supply input OK."""

    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: AtemHub, supply: int, supplies: int) -> None:
        if supplies == 1:
            super().__init__(hub, f"power_supply{supply + 1}", "power_supply")
        else:
            super().__init__(
                hub, f"power_supply{supply + 1}", "power_supply_n", {"supply": str(supply + 1)}
            )
        self._bit = 1 << supply
        self._listen = (("power",),)

    @property
    def is_on(self) -> bool | None:
        """True when this supply feeds the switcher."""
        power = self.hub.client.state.power
        return None if power is None else bool(power & self._bit)


class InTransitionSensor(AtemEntity, BinarySensorEntity):
    """An M/E is running a transition (auto, or the T-bar moved)."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_in_transition", "in_transition", {"me": str(me + 1)})
        self._me = me
        self._listen = (("transition", me),)

    @property
    def is_on(self) -> bool | None:
        """True while a transition runs."""
        return self.hub.client.state.in_transition.get(self._me)

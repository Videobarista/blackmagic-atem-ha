"""Buttons: Cut and Auto per M/E, run a macro, stop the running macro."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands
from .const import SECTION_SWITCHING
from .entity import AtemEntity, number
from .hub import AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the buttons; macro buttons follow the switcher's macro list."""
    hub = entry.runtime_data
    # Monitor only: nothing that controls the switcher.
    if hub.monitor_only or SECTION_SWITCHING not in hub.sections:
        return
    entities: list[ButtonEntity] = []
    for me in range(hub.caps.mix_effects):
        entities.append(MeButton(hub, me, "cut"))
        entities.append(MeButton(hub, me, "auto"))
    entities.append(MacroStopButton(hub))
    async_add_entities(entities)

    created: set[int] = set()

    @callback
    def add_new_macros() -> None:
        new = [index for index in sorted(hub.caps.macros) if index not in created]
        created.update(new)
        if new:
            async_add_entities(MacroButton(hub, index) for index in new)

    add_new_macros()
    entry.async_on_unload(hub.async_add_listener((("macros",),), add_new_macros))


class MeButton(AtemEntity, ButtonEntity):
    """Cut or Auto on an M/E (follows its next-transition selection)."""

    def __init__(self, hub: AtemHub, me: int, action: str) -> None:
        super().__init__(hub, f"me{me + 1}_{action}", f"me_{action}", {"me": str(me + 1)})
        self._me = me
        self._action = action

    async def async_press(self) -> None:
        """Send the transition."""
        if self._action == "cut":
            await self.hub.async_send(commands.cut(self._me))
        else:
            await self.hub.async_send(commands.auto_transition(self._me))


class MacroButton(AtemEntity, ButtonEntity):
    """Run one macro; named after the macro, follows renames."""

    def __init__(self, hub: AtemHub, index: int) -> None:
        self.hub = hub
        self._index = index
        self._number = number(index, len(str(max(hub.caps.macro_slots, 1))))
        super().__init__(hub, f"macro{index + 1}", "macro", self._name_placeholders())
        self._listen = (("macros",),)

    def _name_placeholders(self) -> dict[str, str]:
        """Macro number plus the name the switcher reports (follows renames)."""
        macro_name = self.hub.caps.macros.get(self._index)
        return {"macro": f"{self._number} {macro_name}" if macro_name else self._number}

    @property
    def available(self) -> bool:
        """Unavailable when the macro was deleted on the switcher."""
        return super().available and self._index in self.hub.caps.macros

    async def async_press(self) -> None:
        """Run the macro."""
        await self.hub.async_send(commands.macro_run(self._index))


class MacroStopButton(AtemEntity, ButtonEntity):
    """Stop the running macro."""

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "macro_stop", "macro_stop")

    async def async_press(self) -> None:
        """Stop whatever macro runs."""
        await self.hub.async_send(commands.macro_stop())

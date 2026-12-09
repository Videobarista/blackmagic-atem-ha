"""Buttons: Cut and Auto per M/E, macros, and camera actions (auto focus, ...)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands
from .camera import CAMERA_ACTIONS, CameraAction
from .const import SECTION_CAMERA, SECTION_SWITCHING
from .entity import AtemEntity, camera_label, number, section_name
from .hub import AtemHub

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the buttons; macro buttons follow the switcher's macro list."""
    hub = entry.runtime_data
    async_add_entities(
        CameraActionButton(hub, camera, action, camera_label(hub, camera))
        for camera in hub.cameras
        for action in CAMERA_ACTIONS
        if hub.shading or not action.shading
    )
    if SECTION_SWITCHING not in hub.sections:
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

    _section = SECTION_SWITCHING

    def __init__(self, hub: AtemHub, me: int, action: str) -> None:
        super().__init__(hub, f"me{me + 1}_{action}", f"ME{me + 1} {action.capitalize()}")
        self._me = me
        self._action = action
        self._attr_icon = "mdi:content-cut" if action == "cut" else "mdi:transition"

    async def async_press(self) -> None:
        """Send the transition."""
        if self._action == "cut":
            await self.hub.async_send(commands.cut(self._me))
        else:
            await self.hub.async_send(commands.auto_transition(self._me))


class MacroButton(AtemEntity, ButtonEntity):
    """Run one macro; named after the macro, follows renames."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:script-text-play"

    def __init__(self, hub: AtemHub, index: int) -> None:
        width = len(str(max(hub.caps.macro_slots, 1)))
        self._prefix = section_name(self._section, f"Macro {number(index, width)}")
        super().__init__(hub, f"macro{index + 1}", self._prefix)
        self._index = index
        self._listen = (("macros",),)

    @property
    def name(self) -> str:
        """Macro number plus the name the switcher reports."""
        macro_name = self.hub.caps.macros.get(self._index)
        return f"{self._prefix} {macro_name}" if macro_name else self._prefix

    @property
    def available(self) -> bool:
        """Unavailable when the macro was deleted on the switcher."""
        return super().available and self._index in self.hub.caps.macros

    async def async_press(self) -> None:
        """Run the macro."""
        await self.hub.async_send(commands.macro_run(self._index))


class MacroStopButton(AtemEntity, ButtonEntity):
    """Stop the running macro."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:stop"

    def __init__(self, hub: AtemHub) -> None:
        super().__init__(hub, "macro_stop", "Stop macro")

    async def async_press(self) -> None:
        """Stop whatever macro runs."""
        await self.hub.async_send(commands.macro_stop())


class CameraActionButton(AtemEntity, ButtonEntity):
    """A one-shot camera command: auto focus, auto iris, auto white balance, reset shading."""

    _section = SECTION_CAMERA

    def __init__(self, hub: AtemHub, camera: int, action: CameraAction, label: str) -> None:
        super().__init__(hub, f"camera{camera}_{action.key}", f"{label} {action.name}")
        self._camera = camera
        self._action = action
        self._attr_icon = action.icon

    async def async_press(self) -> None:
        """Send the command to the camera."""
        action = self._action
        await self.hub.async_send(
            commands.camera_control(self._camera, action.category, action.parameter, action.kind)
        )

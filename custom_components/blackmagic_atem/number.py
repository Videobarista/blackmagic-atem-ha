"""Numbers: transition and fade to black rates, camera control values."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import TRANSITION_STYLES, commands, frame_rate
from .camera import CAMERA_VALUES, CameraValue, current_values
from .const import SECTION_CAMERA, SECTION_SWITCHING
from .entity import AtemEntity, camera_label
from .hub import AtemHub

PARALLEL_UPDATES = 0

# Styles with a settable rate: mix, dip, wipe, DVE (a stinger runs its clip).
_RATE_STYLES = (0, 1, 2, 3)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the rate numbers and the camera values."""
    hub = entry.runtime_data
    entities: list[NumberEntity] = []
    if SECTION_SWITCHING in hub.sections:
        for me in range(hub.caps.mix_effects):
            entities.append(TransitionRateNumber(hub, me))
            entities.append(FadeToBlackRateNumber(hub, me))
    for camera in hub.cameras:
        entities.extend(
            CameraNumber(hub, camera, value)
            for value in CAMERA_VALUES
            if hub.shading or not value.shading
        )
    async_add_entities(entities)


def _duration(rate: int | None, video_mode: int | None) -> str | None:
    """A rate in frames as seconds:frames, the way ATEM Software Control shows it."""
    fps = frame_rate(video_mode)
    if rate is None or not fps:
        return None
    whole = round(fps)
    return f"{rate // whole}:{rate % whole:02d}"


class _RateNumber(AtemEntity, NumberEntity):
    """A rate in frames (1-250)."""

    _section = SECTION_SWITCHING

    _attr_icon = "mdi:timer-outline"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = commands.MAX_RATE
    _attr_native_step = 1
    _attr_native_unit_of_measurement = "frames"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The rate as seconds:frames."""
        value = self.native_value
        rate = None if value is None else int(value)
        return {"duration": _duration(rate, self.hub.client.state.video_mode)}


class TransitionRateNumber(_RateNumber):
    """Rate of the M/E's next transition style (mix, dip, wipe or DVE)."""

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_transition_rate", f"ME{me + 1} Transition rate")
        self._me = me
        self._listen = (("transition", me), ("video_mode",))

    def _style(self) -> int | None:
        return self.hub.client.state.transition_style.get(self._me)

    @property
    def available(self) -> bool:
        """Only for styles with a rate (not while a stinger is selected)."""
        return super().available and self._style() in _RATE_STYLES

    @property
    def native_value(self) -> float | None:
        """Rate in frames of the selected style."""
        return self.hub.client.state.transition_rates.get((self._me, self._style()))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Duration and the style the rate belongs to."""
        style = self._style()
        return super().extra_state_attributes | {
            "style": None if style is None else TRANSITION_STYLES.get(style)
        }

    async def async_set_native_value(self, value: float) -> None:
        """Set the rate of the selected style."""
        await self.hub.async_send(commands.transition_rate(self._me, self._style(), int(value)))


class FadeToBlackRateNumber(_RateNumber):
    """Fade to black rate of an M/E."""

    def __init__(self, hub: AtemHub, me: int) -> None:
        super().__init__(hub, f"me{me + 1}_ftb_rate", f"ME{me + 1} Fade to black rate")
        self._me = me
        self._listen = (("ftb", me), ("video_mode",))

    @property
    def native_value(self) -> float | None:
        """Rate in frames."""
        return self.hub.client.state.fade_to_black_rate.get(self._me)

    async def async_set_native_value(self, value: float) -> None:
        """Set the rate."""
        await self.hub.async_send(commands.fade_to_black_rate(self._me, int(value)))


class CameraNumber(AtemEntity, NumberEntity):
    """One camera control value of one camera id."""

    _section = SECTION_CAMERA

    def __init__(self, hub: AtemHub, camera: int, value: CameraValue) -> None:
        super().__init__(
            hub, f"camera{camera}_{value.key}", f"{camera_label(hub, camera)} {value.name}"
        )
        self._camera = camera
        self._value = value
        self._listen = (("camera", camera),)
        self._attr_icon = value.icon
        self._attr_native_min_value = value.minimum
        self._attr_native_max_value = value.maximum
        self._attr_native_step = value.step
        self._attr_native_unit_of_measurement = value.unit
        self._attr_entity_registry_enabled_default = value.enabled
        if value.box:
            self._attr_mode = NumberMode.BOX

    def _reported(self) -> tuple[int, ...] | None:
        params = self.hub.client.state.cameras.get(self._camera, {})
        return params.get((self._value.category, self._value.parameter))

    @property
    def native_value(self) -> float | None:
        """Last value the switcher saw for this camera (unknown until set once)."""
        reported = self._reported()
        if not reported or len(reported) <= self._value.index:
            return None
        return self._value.to_display(reported[self._value.index])

    async def async_set_native_value(self, value: float) -> None:
        """Send the value; the other elements of the parameter keep their value."""
        spec = self._value
        values = current_values(self._reported(), spec.defaults)
        values[spec.index] = spec.to_raw(value)
        await self.hub.async_send(
            commands.camera_control(
                self._camera, spec.category, spec.parameter, spec.kind, tuple(values)
            )
        )

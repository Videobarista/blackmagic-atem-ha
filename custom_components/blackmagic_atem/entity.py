"""Base entity for the Blackmagic ATEM integration."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.components.button import ButtonEntity
from homeassistant.components.number import NumberEntity
from homeassistant.components.select import SelectEntity
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity

from .atem import frame_rate
from .const import SECTION_NAMES
from .hub import AtemHub

_DOMAINS: tuple[tuple[type, str], ...] = (
    (SelectEntity, "select"),
    (NumberEntity, "number"),
    (SwitchEntity, "switch"),
    (ButtonEntity, "button"),
    (BinarySensorEntity, "binary_sensor"),
    (SensorEntity, "sensor"),
)

# Detail attributes of audio strips and cameras: shown, but kept out of the
# recorder (they change with every tweak and are re-sent by the switcher).
DETAIL_ATTRIBUTES = frozenset(
    {
        "pan", "gain", "delay", "max_delay", "eq", "eq_gain", "makeup_gain", "expander",
        "compressor", "compressor_threshold", "compressor_ratio", "compressor_attack",
        "compressor_hold", "compressor_release", "limiter", "limiter_threshold",
        "limiter_attack", "limiter_hold", "limiter_release",
        "iris", "focus", "zoom", "white_balance", "tint", "shutter", "nd_filter", "detail",
        "lift_r", "lift_g", "lift_b", "lift_y", "gamma_r", "gamma_g", "gamma_b", "gamma_y",
        "gain_r", "gain_g", "gain_b", "gain_y", "offset_r", "offset_g", "offset_b",
        "offset_y", "contrast", "pivot", "luma_mix", "hue", "saturation",
    }
)  # fmt: skip


def section_name(section: str | None, name: str) -> str:
    """Prefix a name with its section ("Switching ME1 Program") unless it already starts so."""
    if section is None:
        return name
    prefix = SECTION_NAMES[section]
    return name if name.lower().startswith(prefix.lower()) else f"{prefix} {name}"


def number(value: int, width: int = 2) -> str:
    """1-based, zero-padded number for names that sort well (AUX 01, Macro 001)."""
    return str(value + 1).zfill(width)


def rate_duration(rate: int | None, video_mode: int | None) -> str | None:
    """A rate in frames as seconds:frames, the way ATEM Software Control shows it."""
    fps = frame_rate(video_mode)
    if rate is None or not fps:
        return None
    whole = round(fps)
    return f"{rate // whole}:{rate % whole:02d}"


def channel_label(hub: AtemHub, key: str) -> str:
    """Current label of an audio channel (follows renames on the switcher)."""
    return next((c["label"] for c in hub.caps.audio if c["key"] == key), key)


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
        self._key = key
        self._attr_unique_id = f"{hub.uid}_{key}"
        self._domain = next(domain for cls, domain in _DOMAINS if isinstance(self, cls))
        hub.created_unique_ids.add((self._domain, self._attr_unique_id))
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


class MonitorSensor(AtemEntity, SensorEntity):
    """Monitor only: a select or number of the switcher, shown read-only."""

    _unrecorded_attributes = DETAIL_ATTRIBUTES

    def __init__(self, inner: AtemEntity) -> None:
        self._inner = inner
        self._section = inner._section
        # The control is never added, so it must not count as created.
        inner.hub.created_unique_ids.discard((inner._domain, inner.unique_id))
        super().__init__(inner.hub, inner._key, inner._attr_name or "")
        self._listen = inner._listen
        self._attr_icon = inner.icon
        self._attr_entity_registry_enabled_default = inner.entity_registry_enabled_default
        if isinstance(inner, SelectEntity):
            if inner.translation_key:
                self._attr_translation_key = inner.translation_key
                self._attr_device_class = SensorDeviceClass.ENUM
                self._attr_options = list(inner.options)
        elif isinstance(inner, NumberEntity):
            self._attr_native_unit_of_measurement = inner.native_unit_of_measurement

    @property
    def name(self) -> str | None:
        """Same as the control (follows renames)."""
        return self._inner.name

    @property
    def available(self) -> bool:
        """Same as the control."""
        return self._inner.available

    @property
    def native_value(self) -> Any:
        """The control's current value."""
        if isinstance(self._inner, SelectEntity):
            return self._inner.current_option
        return self._inner.native_value  # type: ignore[attr-defined]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The control's attributes."""
        return self._inner.extra_state_attributes


class MonitorBinarySensor(AtemEntity, BinarySensorEntity):
    """Monitor only: a switch of the switcher (fade to black, keyers), shown read-only."""

    def __init__(self, inner: AtemEntity) -> None:
        self._inner = inner
        self._section = inner._section
        inner.hub.created_unique_ids.discard((inner._domain, inner.unique_id))
        super().__init__(inner.hub, inner._key, inner._attr_name or "")
        self._listen = inner._listen
        self._attr_icon = inner.icon

    @property
    def available(self) -> bool:
        """Same as the switch."""
        return self._inner.available

    @property
    def is_on(self) -> bool | None:
        """The switch's state."""
        return self._inner.is_on  # type: ignore[attr-defined]

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """The switch's attributes."""
        return self._inner.extra_state_attributes

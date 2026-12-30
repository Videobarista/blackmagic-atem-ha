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


def camera_number(hub: AtemHub, camera: int) -> str:
    """'1', or '01' when there are ten or more cameras, so 'Camera 01' names sort well."""
    width = len(str(max(hub.cameras, default=camera)))
    return str(camera).zfill(width)


class AtemEntity(Entity):
    """Pushed by the hub; available while the switcher is connected.

    Names are translated (translation_key). Names of entities in a section
    start with the section ("Switching ME1 Program", "Audio Mic 1"), so the
    device page lists a section's entities together. Parts that come from the
    switcher (input, macro and camera names) are placeholders.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    # Hub change keys this entity listens to (the connection is always added).
    _listen: tuple[tuple[Any, ...], ...] = ()

    def __init__(
        self,
        hub: AtemHub,
        key: str,
        translation_key: str,
        placeholders: dict[str, str] | None = None,
    ) -> None:
        self.hub = hub
        self._key = key
        self._attr_unique_id = f"{hub.uid}_{key}"
        self._domain = next(domain for cls, domain in _DOMAINS if isinstance(self, cls))
        hub.created_unique_ids.add((self._domain, self._attr_unique_id))
        self._attr_translation_key = translation_key
        self._attr_translation_placeholders = placeholders or {}
        self._attr_device_info = hub.device_info

    def _name_placeholders(self) -> dict[str, str]:
        """Placeholders of the name; entities named after a label override this."""
        return dict(self._attr_translation_placeholders)

    def _sync_name(self) -> None:
        """Follow a rename on the switcher (input, macro) without a reload."""
        placeholders = self._name_placeholders()
        if placeholders != self._attr_translation_placeholders:
            self._attr_translation_placeholders = placeholders
            # Home Assistant caches the name built from the placeholders; drop it,
            # as setting _attr_name would, so the next state shows the new label.
            self.__dict__.pop("name", None)

    @property
    def available(self) -> bool:
        """Entities follow the session; the switcher being off is a normal state."""
        return self.hub.connected

    async def async_added_to_hass(self) -> None:
        """Subscribe to the hub's bundled change notifications."""
        self.async_on_remove(self.hub.async_add_listener(self._listen, self._handle_update))

    @callback
    def _handle_update(self) -> None:
        self._sync_name()
        self.async_write_ha_state()


class MonitorSensor(AtemEntity, SensorEntity):
    """Monitor only: a select or number of the switcher, shown read-only."""

    _unrecorded_attributes = DETAIL_ATTRIBUTES

    def __init__(self, inner: AtemEntity) -> None:
        self._inner = inner
        # The control is never added, so it must not count as created.
        inner.hub.created_unique_ids.discard((inner._domain, inner.unique_id))
        # Same translation key: the sensor domain has the same name (and states).
        super().__init__(
            inner.hub, inner._key, inner._attr_translation_key, inner._name_placeholders()
        )
        self._listen = inner._listen
        self._attr_entity_category = inner.entity_category
        self._attr_entity_registry_enabled_default = inner.entity_registry_enabled_default
        if isinstance(inner, SelectEntity):
            if getattr(inner, "_fixed_options", False):
                self._attr_device_class = SensorDeviceClass.ENUM
                self._attr_options = list(inner.options)
        elif isinstance(inner, NumberEntity):
            self._attr_native_unit_of_measurement = inner.native_unit_of_measurement

    def _name_placeholders(self) -> dict[str, str]:
        """Same as the control (follows renames)."""
        return self._inner._name_placeholders()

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
        inner.hub.created_unique_ids.discard((inner._domain, inner.unique_id))
        super().__init__(
            inner.hub, inner._key, inner._attr_translation_key, inner._name_placeholders()
        )
        self._listen = inner._listen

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

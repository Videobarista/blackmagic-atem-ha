"""Numbers: one per audio channel strip, its fader.

The strip is the anchor of one channel: pan, gain, EQ and dynamics are its
attributes and are set with the actions set_audio, set_compressor and
set_limiter (or the strip's tile features). Cameras are sensors (sensor.py).
"""

from __future__ import annotations

import math
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AtemConfigEntry
from .atem import commands
from .const import DOMAIN, SECTION_AUDIO
from .entity import DETAIL_ATTRIBUTES, AtemEntity
from .hub import AtemHub

PARALLEL_UPDATES = 0


def build_entities(hub: AtemHub) -> list[NumberEntity]:
    """The audio strips of this switcher (also used in monitor-only mode)."""
    if SECTION_AUDIO not in hub.sections:
        return []
    return [AudioStrip(hub, channel) for channel in hub.caps.audio]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtemConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the audio strips (as sensors in monitor-only mode)."""
    hub = entry.runtime_data
    if not hub.monitor_only:
        async_add_entities(build_entities(hub))


def _not_supported(what: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="not_supported",
        translation_placeholders={"what": what},
    )


# -- audio --------------------------------------------------------------------

# Classic audio fader: raw 32768 = 0 dB; below -60 dB counts as off (raw 0).
_CLASSIC_FLOOR_DB = -60.0


def _classic_db(raw: int) -> float:
    return _CLASSIC_FLOOR_DB if raw <= 0 else max(_CLASSIC_FLOOR_DB, 20 * math.log10(raw / 32768))


def _classic_raw(db: float) -> int:
    if db <= _CLASSIC_FLOOR_DB:
        return 0
    return min(commands.CLASSIC_GAIN_MAX, round(32768 * 10 ** (db / 20)))


def _hundredths(raw: int | None) -> float | None:
    return None if raw is None else raw / 100


class AudioStrip(AtemEntity, NumberEntity):
    """An audio channel strip: the value is its fader; pan, gain, EQ and dynamics are attributes.

    Input delay is not offered: the switcher did not accept it in live tests.
    """

    _section = SECTION_AUDIO
    _unrecorded_attributes = DETAIL_ATTRIBUTES

    _attr_icon = "mdi:tune-vertical-variant"
    _attr_mode = NumberMode.SLIDER
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = "dB"

    def __init__(self, hub: AtemHub, channel: dict[str, Any]) -> None:
        # Key of version 1.0's fader entity, so existing installations keep it.
        super().__init__(hub, f"{channel['key']}_fader", f"Audio {channel['label']}")
        self._kind = channel["kind"]
        self._index = channel["index"]
        self._source = channel["source"]
        if self._kind == "classic":
            self._attr_native_min_value, self._attr_native_max_value = _CLASSIC_FLOOR_DB, 6.0
            self._listen = (("audio", self._index), ("audio_tally",))
        else:
            self._attr_native_min_value, self._attr_native_max_value = -100.0, 10.0
            self._listen = (("audio", self._index, self._source), ("audio_tally",))
        hub.anchors[self.unique_id] = self

    @property
    def native_value(self) -> float | None:
        """Fader level in dB."""
        state = self.hub.client.state
        if self._kind == "classic":
            audio = state.classic_audio.get(self._index)
            if audio is None or audio.gain is None:
                return None
            return round(_classic_db(audio.gain), 1)
        source = state.fairlight_sources.get((self._index, self._source))
        return None if source is None else source.fader / 100

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """On air (mixed into the program audio), pan, and for Fairlight gain, EQ and dynamics."""
        state = self.hub.client.state
        if self._kind == "classic":
            audio = state.classic_audio.get(self._index)
            balance = None if audio is None or audio.balance is None else audio.balance
            return {
                "on_air": state.classic_audio_tally.get(self._index),
                "pan": None if balance is None else round(balance / 100),
            }
        key = (self._index, self._source)
        source = state.fairlight_sources.get(key)
        dynamics = state.fairlight_dynamics.get(key, {})
        compressor = dynamics.get("compressor", {})
        limiter = dynamics.get("limiter", {})
        attributes: dict[str, Any] = {"on_air": state.fairlight_audio_tally.get(key)}
        if source is not None:
            attributes |= {
                "pan": round(source.balance / 100),
                "gain": source.gain / 100,
                "eq": source.eq_enabled,
                "eq_gain": source.eq_gain / 100,
                "makeup_gain": source.makeup_gain / 100,
            }
        if compressor:
            attributes |= {
                "compressor": compressor["enabled"],
                "compressor_threshold": _hundredths(compressor["threshold"]),
                "compressor_ratio": _hundredths(compressor["ratio"]),
                "compressor_attack": _hundredths(compressor["attack"]),
                "compressor_hold": _hundredths(compressor["hold"]),
                "compressor_release": _hundredths(compressor["release"]),
            }
        if limiter:
            attributes |= {
                "limiter": limiter["enabled"],
                "limiter_threshold": _hundredths(limiter["threshold"]),
                "limiter_attack": _hundredths(limiter["attack"]),
                "limiter_hold": _hundredths(limiter["hold"]),
                "limiter_release": _hundredths(limiter["release"]),
            }
        return attributes

    async def async_set_native_value(self, value: float) -> None:
        """Move the fader."""
        await self.async_set_audio(fader=value)

    async def async_set_audio(
        self,
        *,
        fader: float | None = None,
        pan: float | None = None,
        gain: float | None = None,
        eq: bool | None = None,
        eq_gain: float | None = None,
        makeup_gain: float | None = None,
    ) -> None:
        """Action set_audio: only the given values change."""
        if self._kind == "classic":
            if any(v is not None for v in (gain, eq, eq_gain, makeup_gain)):
                raise _not_supported("gain, EQ and make-up on the classic audio mixer")
            await self.hub.async_send(
                commands.classic_audio(
                    self._index,
                    gain=None if fader is None else _classic_raw(fader),
                    balance=None if pan is None else round(pan * 100),
                )
            )
            return

        def raw(value: float | None) -> int | None:
            return None if value is None else round(value * 100)

        await self.hub.async_send(
            commands.fairlight_source(
                self._index,
                self._source,
                fader=raw(fader),
                gain=raw(gain),
                balance=raw(pan),
                eq=eq,
                eq_gain=raw(eq_gain),
                makeup_gain=raw(makeup_gain),
            )
        )

    def _fairlight_only(self) -> None:
        if self._kind == "classic":
            raise _not_supported("dynamics on the classic audio mixer")

    async def async_set_compressor(
        self,
        *,
        enabled: bool | None = None,
        threshold: float | None = None,
        ratio: float | None = None,
        attack: float | None = None,
        hold: float | None = None,
        release: float | None = None,
    ) -> None:
        """Action set_compressor (dB, ratio, ms)."""
        self._fairlight_only()
        await self.hub.async_send(
            commands.fairlight_compressor(
                self._index,
                self._source,
                enabled=enabled,
                **{
                    name: round(value * 100)
                    for name, value in (
                        ("threshold", threshold),
                        ("ratio", ratio),
                        ("attack", attack),
                        ("hold", hold),
                        ("release", release),
                    )
                    if value is not None
                },
            )
        )

    async def async_set_limiter(
        self,
        *,
        enabled: bool | None = None,
        threshold: float | None = None,
        attack: float | None = None,
        hold: float | None = None,
        release: float | None = None,
    ) -> None:
        """Action set_limiter (dB, ms)."""
        self._fairlight_only()
        await self.hub.async_send(
            commands.fairlight_limiter(
                self._index,
                self._source,
                enabled=enabled,
                **{
                    name: round(value * 100)
                    for name, value in (
                        ("threshold", threshold),
                        ("attack", attack),
                        ("hold", hold),
                        ("release", release),
                    )
                    if value is not None
                },
            )
        )

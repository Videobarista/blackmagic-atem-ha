"""Connection hub wrapping PyATEMMax for the Blackmagic ATEM integration.

PyATEMMax runs its own receive threads and fires callbacks from those
threads. This hub funnels everything into Home Assistant's event loop via
the dispatcher, coalescing bursts of protocol traffic into single updates
so a busy switcher (or a noisy network) never floods HA.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import PyATEMMax

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    AUX_EXTRA_SOURCES,
    CONNECT_TIMEOUT,
    INTERESTING_COMMANDS,
    INTERNAL_SOURCE_NAMES,
    MAX_EXTERNAL_INPUTS,
    ME_EXTRA_SOURCES,
    SIGNAL_ATEM_UPDATE,
    SOURCE_SUPER_SOURCE,
    VIDEO_MODE_FLAG_NAMES,
    VIDEO_MODES,
)

_LOGGER = logging.getLogger(__name__)


def _value(obj: Any) -> int | None:
    """Return the int value of an ATEMConstant (or plain int)."""
    try:
        return int(getattr(obj, "value", obj))
    except (TypeError, ValueError):
        return None


class AtemHub:
    """Manage one connection to an ATEM switcher."""

    def __init__(self, hass: HomeAssistant, host: str, entry_id: str, name: str) -> None:
        self.hass = hass
        self.host = host
        self.entry_id = entry_id
        self.name = name
        self.switcher = PyATEMMax.ATEMMax()
        self.signal = SIGNAL_ATEM_UPDATE.format(entry_id)
        self._dispatch_pending = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    async def async_connect(self) -> None:
        """Register events and start the connection (non-blocking)."""
        events = self.switcher.atem.events
        self.switcher.registerEvent(events.connect, self._on_connection_event)
        self.switcher.registerEvent(events.disconnect, self._on_connection_event)
        self.switcher.registerEvent(events.receive, self._on_receive)
        await self.hass.async_add_executor_job(self.switcher.connect, self.host)

    async def async_wait_connected(self, timeout: float = CONNECT_TIMEOUT) -> bool:
        """Wait until the initial state snapshot has been received."""
        try:
            async with asyncio.timeout(timeout):
                while not self.switcher.connected:
                    await asyncio.sleep(0.25)
        except TimeoutError:
            return False
        return True

    async def async_disconnect(self) -> None:
        """Disconnect from the switcher."""
        try:
            await self.hass.async_add_executor_job(self.switcher.disconnect)
        except Exception:  # noqa: BLE001 - shutdown must never raise
            _LOGGER.debug("Error while disconnecting from %s", self.host, exc_info=True)

    # ------------------------------------------------------------------
    # PyATEMMax event handlers (called from library threads!)
    # ------------------------------------------------------------------
    def _on_connection_event(self, params: dict) -> None:
        self._schedule_dispatch()

    def _on_receive(self, params: dict) -> None:
        if params.get("cmd") in INTERESTING_COMMANDS:
            self._schedule_dispatch()

    def _schedule_dispatch(self) -> None:
        if self._dispatch_pending:
            return
        self._dispatch_pending = True
        self.hass.loop.call_soon_threadsafe(self._async_dispatch)

    @callback
    def _async_dispatch(self) -> None:
        self._dispatch_pending = False
        async_dispatcher_send(self.hass, self.signal)

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return bool(self.switcher.connected)

    @property
    def model(self) -> str:
        model = str(self.switcher.atemModel).strip()
        return model or "ATEM Switcher"

    @property
    def protocol_version(self) -> str | None:
        try:
            major = int(self.switcher.protocolVersion.major)
            minor = int(self.switcher.protocolVersion.minor)
        except (TypeError, ValueError, AttributeError):
            return None
        if major == 0 and minor == 0:
            return None
        return f"{major}.{minor}"

    @property
    def num_aux(self) -> int:
        try:
            return max(0, int(self.switcher.topology.auxBusses))
        except (TypeError, ValueError, AttributeError):
            return 0

    @property
    def has_super_source(self) -> bool:
        try:
            return int(self.switcher.topology.superSources) > 0
        except (TypeError, ValueError, AttributeError):
            return False

    @property
    def program_source(self) -> int | None:
        try:
            return _value(self.switcher.programInput[0].videoSource)
        except Exception:  # noqa: BLE001
            return None

    @property
    def preview_source(self) -> int | None:
        try:
            return _value(self.switcher.previewInput[0].videoSource)
        except Exception:  # noqa: BLE001
            return None

    def aux_source(self, aux_index: int) -> int | None:
        """Current source on AUX bus (0-based index)."""
        try:
            return _value(self.switcher.auxSource[aux_index].input)
        except Exception:  # noqa: BLE001
            return None

    @property
    def video_mode(self) -> int | None:
        try:
            return _value(self.switcher.videoMode.format)
        except Exception:  # noqa: BLE001
            return None

    @property
    def ftb_active(self) -> bool:
        try:
            state = self.switcher.fadeToBlack[0].state
            return bool(state.fullyBlack) or bool(state.inTransition)
        except Exception:  # noqa: BLE001
            return False

    @property
    def in_transition(self) -> bool:
        try:
            return bool(self.switcher.transition[0].inTransition)
        except Exception:  # noqa: BLE001
            return False

    @property
    def power_main(self) -> bool:
        try:
            return bool(self.switcher.power.status.main)
        except Exception:  # noqa: BLE001
            return False

    @property
    def power_backup(self) -> bool:
        try:
            return bool(self.switcher.power.status.backup)
        except Exception:  # noqa: BLE001
            return False

    # ------------------------------------------------------------------
    # Sources / naming
    # ------------------------------------------------------------------
    def source_name(self, source: int) -> str:
        """Best available human name for a video source id."""
        try:
            long_name = str(self.switcher.inputProperties[source].longName).strip()
        except Exception:  # noqa: BLE001
            long_name = ""
        if long_name:
            return long_name
        if source in INTERNAL_SOURCE_NAMES:
            return INTERNAL_SOURCE_NAMES[source]
        return f"Input {source}"

    def _input_exists(self, source: int) -> bool:
        try:
            props = self.switcher.inputProperties[source]
            return bool(
                str(props.longName).strip() or str(props.shortName).strip()
            )
        except Exception:  # noqa: BLE001
            return False

    def external_inputs(self) -> list[int]:
        """External input ids (1..N) reported by the switcher."""
        found = [
            src
            for src in range(1, MAX_EXTERNAL_INPUTS + 1)
            if self._input_exists(src)
        ]
        if found:
            return found
        # Fallback if input properties were not (yet) received.
        try:
            count = int(self.switcher.topology.sources)
        except (TypeError, ValueError, AttributeError):
            count = 0
        count = min(count, MAX_EXTERNAL_INPUTS) if count > 0 else 8
        return list(range(1, count + 1))

    def me_sources(self) -> list[int]:
        """Selectable sources for the program/preview bus."""
        sources = self.external_inputs()
        for src in ME_EXTRA_SOURCES:
            if src == SOURCE_SUPER_SOURCE and not self.has_super_source:
                continue
            sources.append(src)
        return sources

    def aux_sources(self) -> list[int]:
        """Selectable sources for an AUX bus."""
        sources = self.external_inputs()
        for src in AUX_EXTRA_SOURCES:
            if src == SOURCE_SUPER_SOURCE and not self.has_super_source:
                continue
            sources.append(src)
        return sources

    def source_options(self, sources: list[int]) -> dict[str, int]:
        """Map of unique option label -> source id."""
        options: dict[str, int] = {}
        for src in sources:
            label = self.source_name(src)
            if label in options:
                label = f"{label} ({src})"
            options[label] = src
        return options

    def supported_video_modes(self) -> dict[str, int]:
        """Map of video mode label -> protocol value, filtered by capability."""
        modes: dict[str, int] = {}
        try:
            cfg = self.switcher.videoMixer.config.modes
        except Exception:  # noqa: BLE001
            cfg = None
        for value, flag in VIDEO_MODE_FLAG_NAMES.items():
            supported = True
            if cfg is not None:
                try:
                    supported = bool(getattr(cfg, flag))
                except Exception:  # noqa: BLE001
                    supported = False
            if supported:
                modes[VIDEO_MODES[value]] = value
        if not modes:
            modes = {label: value for value, label in VIDEO_MODES.items()}
        return modes

    # ------------------------------------------------------------------
    # Commands (blocking-ish: run via executor)
    # ------------------------------------------------------------------
    @property
    def _me1(self) -> Any:
        return self.switcher.atem.mixEffects.mixEffect1

    def set_program(self, source: int) -> None:
        self.switcher.setProgramInputVideoSource(self._me1, source)

    def set_preview(self, source: int) -> None:
        self.switcher.setPreviewInputVideoSource(self._me1, source)

    def cut(self) -> None:
        self.switcher.execCutME(self._me1)

    def auto(self) -> None:
        self.switcher.execAutoME(self._me1)

    def toggle_ftb(self) -> None:
        self.switcher.execFadeToBlackME(self._me1)

    def set_aux(self, aux_index: int, source: int) -> None:
        self.switcher.setAuxSourceInput(aux_index, source)

    def set_video_mode(self, mode: int) -> None:
        self.switcher.setVideoModeFormat(mode)

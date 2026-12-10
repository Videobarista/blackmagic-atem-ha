"""Connection manager for one switcher.

Keeps the session up (reconnecting with exponential back-off while the
switcher is off), bundles the switcher's pushed changes into one state write
per entity, keeps the capability snapshot current and turns the switcher's
own messages ("Warn") into an entity and an event instead of log lines.

The switcher stays silent about most streaming and recording problems (it
keeps "connecting" forever without a working stream, and drops a recording
when the disk is full), so the hub watches those states and adds its own
remarks to the same entity, whoever started the stream or recording.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .atem import (
    AtemClient,
    AtemConnectionError,
    AtemError,
    AtemRefusedError,
    normalize_unique_id,
    recording_error,
    recording_state,
    streaming_error,
    streaming_state,
)
from .capabilities import Capabilities
from .const import (
    CONF_CAMERAS,
    CONF_HOST,
    CONF_MONITOR_ONLY,
    CONF_PORT,
    CONF_SECTIONS,
    DEFAULT_PORT,
    DEFAULT_SECTIONS,
    DOMAIN,
    EVENT_MIXER_MESSAGE,
    MANUFACTURER,
    READY_MESSAGE,
    RECONNECT_MAX_DELAY,
    RECONNECT_MIN_DELAY,
    SECTION_CAMERA,
    STORAGE_VERSION,
    UPDATE_BUNDLE_DELAY,
)

_LOGGER = logging.getLogger(__name__)

# Plain-language disk problems for the mixer message.
DISK_PROBLEMS = {
    "no_media": "no disk",
    "media_full": "disk full",
    "media_error": "disk error",
    "media_unformatted": "disk not formatted",
    "dropping_frames": "disk too slow (dropping frames)",
    "unknown": "unknown disk problem",
}
# How long "connecting" may take before the mixer message says so.
STREAM_CONNECT_TIMEOUT = 10.0

# Listener key that every listener also gets: connection up or down.
KEY_CONNECTION = ("connection",)
_RESNAPSHOT_KEYS = {
    ("sources",),
    ("macros",),
    ("identity",),
    ("topology",),
    ("audio_inputs",),
    ("media_pool",),
}


class AtemHub:
    """One switcher: session, capabilities, listeners."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.host: str = entry.data[CONF_HOST]
        self.port: int = entry.data.get(CONF_PORT, DEFAULT_PORT)
        self.sections: set[str] = set(entry.options.get(CONF_SECTIONS, DEFAULT_SECTIONS))
        # Monitor only: entities show the switcher's state, nothing is ever sent.
        self.monitor_only: bool = bool(entry.options.get(CONF_MONITOR_ONLY, False))
        # Camera ids that get an entity.
        self.cameras: list[int] = []
        if SECTION_CAMERA in self.sections:
            self.cameras = sorted(
                {int(c) for c in entry.options.get(CONF_CAMERAS, []) if str(c).isdigit()}
                & set(range(1, 256))
            )
        self.uid: str = entry.unique_id or entry.entry_id
        self.client = AtemClient(
            self.host, self.port, on_change=self._on_change, on_disconnect=self._on_disconnect
        )
        self.caps: Capabilities = Capabilities(product_name=entry.title)
        self.message: str = READY_MESSAGE
        self.message_time: Any = None
        self.message_count = 0
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        # (domain, unique id) of every entity built for this setup; others get removed.
        self.created_unique_ids: set[tuple[str, str]] = set()
        # Entities that actions can target (audio strips, cameras, rates), by unique id.
        self.anchors: dict[str, Any] = {}
        self._listeners: dict[tuple[Any, ...], set[CALLBACK_TYPE]] = {}
        self._pending: set[tuple[Any, ...]] = set()
        self._flush_handle: asyncio.TimerHandle | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._offline_logged = False
        self._refused_logged = False
        # Last seen (state, error) of streaming and recording, for the remarks.
        self._streaming_seen: tuple[str, str | None] | None = None
        self._recording_seen: tuple[str, str] | None = None
        self._stream_warned = False
        self._connect_timer: asyncio.TimerHandle | None = None
        # When the current stream went on air (None while not streaming).
        self.stream_started: Any = None

    # -- lifecycle -------------------------------------------------------------

    @property
    def connected(self) -> bool:
        """True while the session is up."""
        return self.client.connected

    @property
    def serial(self) -> str | None:
        """The switcher's own unique id (shown as serial number)."""
        return self.caps.unique_id or normalize_unique_id(self.entry.unique_id)

    @property
    def device_info(self) -> DeviceInfo:
        """One device per switcher; sections are grouped by entity name."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.uid)},
            name=self.entry.title,
            manufacturer=MANUFACTURER,
            model=self.caps.product_name,
            sw_version=f"Protocol {self.caps.protocol}" if self.caps.protocol else None,
            serial_number=self.serial,
        )

    @callback
    def async_post_message(self, text: str) -> None:
        """Show a remark of the integration itself in the mixer message entity."""
        self.message = text[:255]
        self.message_time = dt_util.utcnow()
        self.message_count += 1
        self.hass.bus.async_fire(
            EVENT_MIXER_MESSAGE,
            {"entry_id": self.entry.entry_id, "host": self.host, "message": self.message},
        )
        self._pending.add(("message",))
        if self._flush_handle is None:
            self._flush_handle = self.hass.loop.call_later(UPDATE_BUNDLE_DELAY, self._flush)

    async def async_setup(self) -> None:
        """Connect, or fall back to the stored snapshot when the switcher is off."""
        stored = await self._store.async_load()
        try:
            await self.client.connect()
        except AtemConnectionError as err:
            if not stored:
                raise ConfigEntryNotReady(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"host": self.host, "error": str(err)},
                ) from err
            self.caps = Capabilities.from_dict(stored)
            self._log_offline(err)
            return
        self.caps = Capabilities.from_state(self.client.state)
        self._reset_watch()
        if not stored or Capabilities.from_dict(stored) != self.caps:
            await self._store.async_save(self.caps.to_dict())
        _LOGGER.debug("Connected to %s (%s)", self.host, self.caps.product_name)

    @callback
    def async_start(self) -> None:
        """Start reconnecting in the background if setup found the switcher off."""
        if not self.connected:
            self._start_reconnect()

    async def async_stop(self) -> None:
        """Close the session and stop reconnecting."""
        self._stopping = True
        self._cancel_connect_timer()
        if self._flush_handle is not None:
            self._flush_handle.cancel()
            self._flush_handle = None
        task, self._reconnect_task = self._reconnect_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await self.client.disconnect()

    # -- commands -------------------------------------------------------------

    async def async_send(self, *commands: bytes) -> None:
        """Send commands; raises HomeAssistantError when not connected or monitor only."""
        if self.monitor_only:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="monitor_only")
        try:
            self.client.send(*commands)
        except AtemError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="not_connected",
                translation_placeholders={"host": self.host},
            ) from err

    # -- listeners --------------------------------------------------------------

    @callback
    def async_add_listener(
        self, keys: Iterable[tuple[Any, ...]], update: CALLBACK_TYPE
    ) -> Callable[[], None]:
        """Call update (bundled) when one of keys changes or the connection changes."""
        registered = {KEY_CONNECTION, *keys}
        for key in registered:
            self._listeners.setdefault(key, set()).add(update)

        @callback
        def remove() -> None:
            for key in registered:
                self._listeners.get(key, set()).discard(update)

        return remove

    @callback
    def _on_change(self, changes: set[tuple[Any, ...]]) -> None:
        if changes & _RESNAPSHOT_KEYS:
            self._refresh_snapshot()
        if ("message",) in changes:
            self._handle_message()
        if ("streaming",) in changes:
            self._watch_streaming()
        if ("recording",) in changes:
            self._watch_recording()
        self._pending |= changes
        if self._flush_handle is None:
            self._flush_handle = self.hass.loop.call_later(UPDATE_BUNDLE_DELAY, self._flush)

    @callback
    def _flush(self) -> None:
        self._flush_handle = None
        pending, self._pending = self._pending, set()
        updates: set[CALLBACK_TYPE] = set()
        for key in pending:
            updates |= self._listeners.get(key, set())
        for update in updates:
            update()

    @callback
    def _notify_all(self) -> None:
        updates: set[CALLBACK_TYPE] = set()
        for listeners in self._listeners.values():
            updates |= listeners
        for update in updates:
            update()

    @callback
    def _handle_message(self) -> None:
        state = self.client.state
        self.message = state.message
        self.message_time = dt_util.utcnow()
        self.message_count += 1
        # The switcher's own remarks ("DVE unavailable", ...) are everyday
        # events, not integration errors: entity + event, debug log only.
        _LOGGER.debug("Message from %s: %s", self.host, self.message)
        self.hass.bus.async_fire(
            EVENT_MIXER_MESSAGE,
            {"entry_id": self.entry.entry_id, "host": self.host, "message": self.message},
        )

    # -- streaming and recording remarks ---------------------------------------

    def _streaming_now(self) -> tuple[str, str | None] | None:
        raw = self.client.state.streaming
        return None if raw is None else (streaming_state(raw), streaming_error(raw))

    def _recording_now(self) -> tuple[str, str] | None:
        raw = self.client.state.recording
        return None if raw is None else (recording_state(raw), recording_error(raw))

    @callback
    def _reset_watch(self) -> None:
        """Take the current state as the baseline: no remarks for what was already so."""
        self._streaming_seen = self._streaming_now()
        self._recording_seen = self._recording_now()
        self._stream_warned = False
        self.stream_started = None
        if self._streaming_seen is not None and self._streaming_seen[0] == "streaming":
            # Already on air: the switcher's own duration tells since when.
            elapsed = self.client.state.stream_duration or 0
            self.stream_started = dt_util.utcnow() - timedelta(seconds=elapsed)
        self._cancel_connect_timer()
        if self._streaming_seen is not None and self._streaming_seen[0] == "connecting":
            self._start_connect_timer()

    @callback
    def _watch_streaming(self) -> None:
        now = self._streaming_now()
        before, self._streaming_seen = self._streaming_seen, now
        if now is None or before is None:
            return
        state, error = now
        if state == "streaming" and before[0] != "streaming":
            self.stream_started = dt_util.utcnow()
        elif state != "streaming":
            self.stream_started = None
        if error is not None and error != before[1]:
            self._stream_warned = True
            self.async_post_message(f"Streaming error: {error.replace('_', ' ')}")
        elif before[0] == "streaming" and state == "connecting":
            self._stream_warned = True
            self.async_post_message("Streaming connection lost; the switcher keeps reconnecting")
        elif state == "streaming" and before[0] != "streaming" and self._stream_warned:
            self._stream_warned = False
            self.async_post_message("Streaming connected")
        if state == "connecting":
            self._start_connect_timer()
        else:
            self._cancel_connect_timer()
        if state == "idle":
            self._stream_warned = False

    @callback
    def _start_connect_timer(self) -> None:
        if self._connect_timer is None:
            self._connect_timer = self.hass.loop.call_later(
                STREAM_CONNECT_TIMEOUT, self._still_connecting
            )

    @callback
    def _cancel_connect_timer(self) -> None:
        if self._connect_timer is not None:
            self._connect_timer.cancel()
            self._connect_timer = None

    @callback
    def _still_connecting(self) -> None:
        self._connect_timer = None
        now = self._streaming_now()
        if self.connected and now is not None and now[0] == "connecting":
            self._stream_warned = True
            self.async_post_message(
                f"Streaming is still connecting after {STREAM_CONNECT_TIMEOUT:.0f} s: "
                "check the stream settings and the network"
            )

    @callback
    def _watch_recording(self) -> None:
        now = self._recording_now()
        before, self._recording_seen = self._recording_seen, now
        if now is None or before is None:
            return
        state, problem = now
        busy = ("recording", "stopping")
        if problem not in ("none", before[1]) and (state in busy or before[0] in busy):
            text = DISK_PROBLEMS.get(problem, problem)
            prefix = "Recording" if state == "recording" else "Recording stopped"
            self.async_post_message(f"{prefix}: {text}")

    @callback
    def _refresh_snapshot(self) -> None:
        caps = Capabilities.from_state(self.client.state)
        if caps.structure() != self.caps.structure():
            # Changed names or source lists are handled live; a different
            # number of M/Es, keyers, outputs etc. needs new entities.
            self.caps = caps
            self.hass.async_create_task(self._async_save_and_reload(caps))
            return
        if caps != self.caps:
            self.caps = caps
            self._store.async_delay_save(caps.to_dict, 10)

    async def _async_save_and_reload(self, caps: Capabilities) -> None:
        await self._store.async_save(caps.to_dict())
        _LOGGER.info("ATEM at %s reports a different layout; reloading its entities", self.host)
        self.hass.config_entries.async_schedule_reload(self.entry.entry_id)

    # -- connection handling ------------------------------------------------------

    @callback
    def _on_disconnect(self, reason: str) -> None:
        if self._stopping:
            return
        self._cancel_connect_timer()
        self._streaming_seen = self._recording_seen = None
        _LOGGER.info(
            "Lost connection to ATEM at %s (%s); reconnecting in the background", self.host, reason
        )
        self._offline_logged = True
        self._notify_all()
        self._start_reconnect()

    @callback
    def _start_reconnect(self) -> None:
        if self._stopping or (self._reconnect_task and not self._reconnect_task.done()):
            return
        self._reconnect_task = self.entry.async_create_background_task(
            self.hass, self._reconnect_loop(), f"{DOMAIN} reconnect {self.host}"
        )

    async def _reconnect_loop(self) -> None:
        delay = RECONNECT_MIN_DELAY
        while not self._stopping:
            await asyncio.sleep(delay)
            try:
                await self.client.connect()
            except AtemRefusedError as err:
                if not self._refused_logged:
                    _LOGGER.warning(
                        "ATEM at %s refused the connection (code %s): all client slots may be "
                        "in use by panels and ATEM Software Control; still retrying",
                        self.host,
                        err.code,
                    )
                    self._refused_logged = True
            except AtemConnectionError as err:
                _LOGGER.debug("ATEM at %s still unreachable: %s", self.host, err)
            else:
                self._connected_again()
                return
            delay = min(delay * 2, RECONNECT_MAX_DELAY)

    @callback
    def _connected_again(self) -> None:
        if self._offline_logged:
            _LOGGER.info("Connection to ATEM at %s restored", self.host)
        self._offline_logged = False
        self._refused_logged = False
        self.message = READY_MESSAGE
        self._reset_watch()
        self._refresh_snapshot()
        self._notify_all()

    def _log_offline(self, err: Exception) -> None:
        _LOGGER.info(
            "ATEM at %s is not reachable (%s); its entities stay unavailable until it is back",
            self.host,
            err,
        )
        self._offline_logged = True

"""Connection manager for one switcher.

Keeps the session up (reconnecting with exponential back-off while the
switcher is off), bundles the switcher's pushed changes into one state write
per entity, keeps the capability snapshot current and turns the switcher's
own messages ("Warn") into an entity and an event instead of log lines.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .atem import AtemClient, AtemConnectionError, AtemError, AtemRefusedError, normalize_unique_id
from .capabilities import Capabilities
from .const import (
    CONF_HOST,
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
    STORAGE_VERSION,
    UPDATE_BUNDLE_DELAY,
)

_LOGGER = logging.getLogger(__name__)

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
        # Unique ids of every entity built for this setup (stale ones get removed).
        self.created_unique_ids: set[str] = set()
        self._listeners: dict[tuple[Any, ...], set[CALLBACK_TYPE]] = {}
        self._pending: set[tuple[Any, ...]] = set()
        self._flush_handle: asyncio.TimerHandle | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._offline_logged = False
        self._refused_logged = False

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
        """Send commands; raises HomeAssistantError when the switcher is not connected."""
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
        self._refresh_snapshot()
        self._notify_all()

    def _log_offline(self, err: Exception) -> None:
        _LOGGER.info(
            "ATEM at %s is not reachable (%s); its entities stay unavailable until it is back",
            self.host,
            err,
        )
        self._offline_logged = True

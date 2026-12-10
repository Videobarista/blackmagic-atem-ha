"""Config flow for the Blackmagic ATEM integration."""

from __future__ import annotations

from ipaddress import ip_address
import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import (
    BooleanSelector,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .atem import (
    AtemClient,
    AtemConnectionError,
    AtemRefusedError,
    async_query_service_info,
    is_atem_service,
    normalize_unique_id,
    unique_id_from_properties,
)
from .atem.state import clean_text
from .const import (
    ALL_SECTIONS,
    CONF_CAMERAS,
    CONF_HOST,
    CONF_MONITOR_ONLY,
    CONF_PORT,
    CONF_SECTIONS,
    DEFAULT_PORT,
    DEFAULT_SECTIONS,
    DOMAIN,
    SECTION_CAMERA,
)

_LOGGER = logging.getLogger(__name__)


def _host_schema(host: str = "", port: int = DEFAULT_PORT) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=host): str,
            vol.Optional(CONF_PORT, default=port): cv.port,
        }
    )


def _sections_schema(current: list[str], monitor_only: bool = False) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_SECTIONS, default=current): SelectSelector(
                SelectSelectorConfig(
                    options=ALL_SECTIONS,
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                    translation_key="sections",
                )
            ),
            vol.Required(CONF_MONITOR_ONLY, default=monitor_only): BooleanSelector(),
        }
    )


def _section_options(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_SECTIONS: user_input[CONF_SECTIONS],
        CONF_MONITOR_ONLY: bool(user_input.get(CONF_MONITOR_ONLY, False)),
    }


def _cameras_schema(available: dict[int, str], current: list[str], saved: list[str]) -> vol.Schema:
    """Camera ids to control, labelled with the input names.

    Cameras chosen before stay on offer, also when the switcher is not reachable.
    """
    ids = sorted(set(available) | {int(c) for c in [*current, *saved] if str(c).isdigit()})
    options = [
        SelectOptionDict(
            value=str(cam), label=f"{cam}: {available[cam]}" if cam in available else str(cam)
        )
        for cam in ids
    ]
    return vol.Schema(
        {
            vol.Required(CONF_CAMERAS, default=[str(c) for c in current]): SelectSelector(
                SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
            ),
        }
    )


def _camera_options(user_input: dict[str, Any]) -> dict[str, Any]:
    cameras = sorted({int(c) for c in user_input[CONF_CAMERAS] if str(c).isdigit()})
    return {CONF_CAMERAS: [str(c) for c in cameras]}


def _reconfigure_schema(
    host: str, port: int, sections: list[str], monitor_only: bool
) -> vol.Schema:
    return _host_schema(host, port).extend(_sections_schema(sections, monitor_only).schema)


# A host name: dot-separated labels of letters, digits and hyphens (RFC 1123).
_HOSTNAME = re.compile(
    r"(?=.{1,253}\.?$)(?!-)[A-Za-z0-9-]{1,63}(?<!-)(?:\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))*\.?"
)


def _valid_host(host: str) -> bool:
    """An IPv4/IPv6 address or a valid host name, nothing else."""
    try:
        ip_address(host)
    except ValueError:
        return _HOSTNAME.fullmatch(host) is not None
    return True


async def _probe(host: str, port: int) -> tuple[str, str | None, dict[int, str]]:
    """Connect once; return (product name, unique id or None, cameras with their input names).

    Raises AtemConnectionError.
    """
    client = AtemClient(host, port)
    try:
        await client.connect()
    finally:
        await client.disconnect()
    state = client.state
    unique_id = state.unique_id
    if unique_id is None:
        info = await async_query_service_info(host)
        unique_id = info.unique_id if info else None
    cameras = {cam: state.sources[cam].label for cam in state.camera_ids()}
    return state.product_name or f"ATEM ({host})", unique_id, cameras


class AtemConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add an ATEM switcher by hand or from discovery."""

    VERSION = 1

    def __init__(self) -> None:
        self._host = ""
        self._port = DEFAULT_PORT
        self._title = ""
        self._cameras: dict[int, str] = {}
        self._options: dict[str, Any] = {}
        self._data: dict[str, Any] = {}

    async def _async_test(self, host: str, port: int, errors: dict[str, str]) -> str | None:
        """Connect to the switcher; return its unique id (or None) or fill errors."""
        try:
            title, unique_id, self._cameras = await _probe(host, port)
        except AtemRefusedError:
            errors["base"] = "no_free_slot"
        except AtemConnectionError:
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error while connecting to %s", host)
            errors["base"] = "unknown"
        else:
            self._title = title
            return unique_id
        return None

    async def _async_confirms_id(self, host: str, port: int, unique_id: str) -> bool:
        """True when the switcher at host reports this unique id."""
        try:
            _title, reported, _cameras = await _probe(host, port)
        except AtemConnectionError:
            return False
        return normalize_unique_id(reported) == normalize_unique_id(unique_id)

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the switcher's address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            if not _valid_host(host):
                errors[CONF_HOST] = "invalid_host"
            else:
                unique_id = await self._async_test(host, port, errors)
                if not errors:
                    await self.async_set_unique_id(unique_id or f"{host}:{port}")
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                    self._host, self._port = host, port
                    return await self.async_step_sections()
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(_host_schema(), user_input or {}),
            errors=errors,
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """An ATEM announced itself on the network."""
        if not is_atem_service(discovery_info.type, discovery_info.properties):
            return self.async_abort(reason="not_atem")
        unique_id = unique_id_from_properties(discovery_info.properties)
        if unique_id is None:
            return self.async_abort(reason="no_unique_id")
        host = discovery_info.host
        port = discovery_info.port or DEFAULT_PORT
        await self.async_set_unique_id(unique_id)
        # A known switcher with a new IP address: update it, no new device. An
        # announcement is easy to fake, so the new address must confirm the id.
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, unique_id)
        if entry is not None and entry.data.get(CONF_HOST) != host:
            if not await self._async_confirms_id(host, entry.data.get(CONF_PORT, port), unique_id):
                return self.async_abort(reason="unverified_address")
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._host = host
        self._port = port
        name = (
            clean_text(str(discovery_info.properties.get("name", "")).encode())
            or (discovery_info.name.split(".", 1)[0])
        )
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered switcher (and check that it answers)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self._async_test(self._host, self._port, errors)
            if not errors:
                return await self.async_step_sections()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": self.context.get("title_placeholders", {}).get("name", self._host),
                "host": self._host,
            },
            errors=errors,
        )

    async def async_step_sections(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose which parts of the switcher get entities."""
        if user_input is not None:
            self._options = _section_options(user_input)
            if SECTION_CAMERA in user_input[CONF_SECTIONS]:
                return await self.async_step_cameras()
            return self._async_finish()
        return self.async_show_form(
            step_id="sections", data_schema=_sections_schema(DEFAULT_SECTIONS)
        )

    async def async_step_cameras(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the camera ids to control."""
        errors: dict[str, str] = {}
        current = self._options.get(CONF_CAMERAS, [])
        if user_input is not None:
            current = user_input[CONF_CAMERAS]
            if not current:
                errors[CONF_CAMERAS] = "no_cameras"
            else:
                self._options.update(_camera_options(user_input))
                return self._async_finish()
        return self.async_show_form(
            step_id="cameras",
            data_schema=_cameras_schema(
                self._cameras, current, self._options.get(CONF_CAMERAS, [])
            ),
            errors=errors,
        )

    @callback
    def _async_finish(self) -> ConfigFlowResult:
        if self.source == SOURCE_RECONFIGURE:
            entry = self._get_reconfigure_entry()
            return self.async_update_reload_and_abort(
                entry, data_updates=self._data, options={**entry.options, **self._options}
            )
        return self.async_create_entry(
            title=self._title,
            data={CONF_HOST: self._host, CONF_PORT: self._port},
            options=self._options,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address and the sections of a configured switcher."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        host = entry.data[CONF_HOST]
        port = entry.data.get(CONF_PORT, DEFAULT_PORT)
        sections = entry.options.get(CONF_SECTIONS, DEFAULT_SECTIONS)
        monitor_only = entry.options.get(CONF_MONITOR_ONLY, False)
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            sections = user_input[CONF_SECTIONS]
            monitor_only = user_input[CONF_MONITOR_ONLY]
            if not _valid_host(host):
                errors[CONF_HOST] = "invalid_host"
            else:
                unique_id = await self._async_test(host, port, errors)
                if not errors:
                    if unique_id and normalize_unique_id(entry.unique_id):
                        await self.async_set_unique_id(unique_id)
                        self._abort_if_unique_id_mismatch(reason="wrong_device")
                    self._data = {CONF_HOST: host, CONF_PORT: port}
                    self._options = {**entry.options, **_section_options(user_input)}
                    if SECTION_CAMERA in sections:
                        return await self.async_step_cameras()
                    return self._async_finish()
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_reconfigure_schema(host, port, sections, monitor_only),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Sections can be changed later."""
        return AtemOptionsFlow()


class AtemOptionsFlow(OptionsFlowWithReload):
    """Change the sections and cameras of a configured switcher (it reloads after saving)."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the sections."""
        if user_input is not None:
            self._options = {**self.config_entry.options, **_section_options(user_input)}
            if SECTION_CAMERA in user_input[CONF_SECTIONS]:
                return await self.async_step_cameras()
            return self.async_create_entry(data=self._options)
        options = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=_sections_schema(
                options.get(CONF_SECTIONS, DEFAULT_SECTIONS), options.get(CONF_MONITOR_ONLY, False)
            ),
        )

    async def async_step_cameras(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the camera ids."""
        errors: dict[str, str] = {}
        current = self._options.get(CONF_CAMERAS, [])
        if user_input is not None:
            current = user_input[CONF_CAMERAS]
            if not current:
                errors[CONF_CAMERAS] = "no_cameras"
            else:
                return self.async_create_entry(
                    data={**self._options, **_camera_options(user_input)}
                )
        available: dict[int, str] = {}
        if self.config_entry.state is ConfigEntryState.LOADED:
            caps = self.config_entry.runtime_data.caps
            available = {cam: caps.label(cam) for cam in caps.cameras}
        return self.async_show_form(
            step_id="cameras",
            data_schema=_cameras_schema(available, current, self._options.get(CONF_CAMERAS, [])),
            errors=errors,
        )

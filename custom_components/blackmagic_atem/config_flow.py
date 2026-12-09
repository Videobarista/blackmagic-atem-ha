"""Config flow for the Blackmagic ATEM integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode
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
    CONF_HOST,
    CONF_PORT,
    CONF_SECTIONS,
    DEFAULT_PORT,
    DEFAULT_SECTIONS,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


def _host_schema(host: str = "", port: int = DEFAULT_PORT) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=host): str,
            vol.Optional(CONF_PORT, default=port): cv.port,
        }
    )


def _sections_schema(current: list[str]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_SECTIONS, default=current): SelectSelector(
                SelectSelectorConfig(
                    options=ALL_SECTIONS,
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                    translation_key="sections",
                )
            )
        }
    )


def _valid_host(host: str) -> bool:
    """An IP address or host name: 1-253 printable characters without spaces."""
    return 0 < len(host) <= 253 and all(ch.isprintable() and not ch.isspace() for ch in host)


async def _probe(host: str, port: int) -> tuple[str, str | None]:
    """Connect once; return (product name, unique id or None). Raises AtemConnectionError."""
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
    return state.product_name or f"ATEM ({host})", unique_id


class AtemConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add an ATEM switcher by hand or from discovery."""

    VERSION = 1

    def __init__(self) -> None:
        self._host = ""
        self._port = DEFAULT_PORT
        self._title = ""

    async def _async_test(self, host: str, port: int, errors: dict[str, str]) -> str | None:
        """Connect to the switcher; return its unique id (or None) or fill errors."""
        try:
            title, unique_id = await _probe(host, port)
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
        await self.async_set_unique_id(unique_id)
        # A known switcher with a new IP address: update it, no new device.
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._host = host
        self._port = discovery_info.port or DEFAULT_PORT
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
            return self.async_create_entry(
                title=self._title,
                data={CONF_HOST: self._host, CONF_PORT: self._port},
                options={CONF_SECTIONS: user_input[CONF_SECTIONS]},
            )
        return self.async_show_form(
            step_id="sections", data_schema=_sections_schema(DEFAULT_SECTIONS)
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address of a configured switcher."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            if not _valid_host(host):
                errors[CONF_HOST] = "invalid_host"
            else:
                unique_id = await self._async_test(host, port, errors)
                if not errors:
                    if unique_id and normalize_unique_id(entry.unique_id):
                        await self.async_set_unique_id(unique_id)
                        self._abort_if_unique_id_mismatch(reason="wrong_device")
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_HOST: host, CONF_PORT: port}
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_host_schema(
                entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT)
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Sections can be changed later."""
        return AtemOptionsFlow()


class AtemOptionsFlow(OptionsFlowWithReload):
    """Change the sections of a configured switcher (the entry reloads after saving)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the sections."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_SECTIONS, DEFAULT_SECTIONS)
        return self.async_show_form(step_id="init", data_schema=_sections_schema(current))

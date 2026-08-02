"""Config flow for the Blackmagic ATEM Switcher integration."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PROBE_TIMEOUT

_LOGGER = logging.getLogger(__name__)

DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Optional(CONF_NAME): str,
    }
)


async def _async_probe(hass: HomeAssistant, host: str) -> str | None:
    """Try to connect to the switcher; return its model name or None."""
    import PyATEMMax  # noqa: PLC0415 - keep import out of event loop startup

    switcher = PyATEMMax.ATEMMax()
    try:
        await hass.async_add_executor_job(switcher.connect, host)
        async with asyncio.timeout(PROBE_TIMEOUT):
            while not switcher.connected:
                await asyncio.sleep(0.25)
        model = str(switcher.atemModel).strip()
        return model or "ATEM Switcher"
    except TimeoutError:
        return None
    except Exception:  # noqa: BLE001 - any failure means: not reachable
        _LOGGER.debug("Probe of %s failed", host, exc_info=True)
        return None
    finally:
        try:
            await hass.async_add_executor_job(switcher.disconnect)
        except Exception:  # noqa: BLE001
            pass


class AtemConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Blackmagic ATEM switcher."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            await self.async_set_unique_id(host)
            self._abort_if_unique_id_configured()

            model = await _async_probe(self.hass, host)
            if model is None:
                errors["base"] = "cannot_connect"
            else:
                title = (user_input.get(CONF_NAME) or "").strip() or model
                return self.async_create_entry(title=title, data={CONF_HOST: host})

        return self.async_show_form(
            step_id="user", data_schema=DATA_SCHEMA, errors=errors
        )

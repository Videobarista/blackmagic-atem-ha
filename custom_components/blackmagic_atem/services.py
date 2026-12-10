"""Actions: set the parts of an audio strip, a camera or the rates that have no entity.

Each action targets the anchor entity of what it changes: an audio strip
(set_audio, set_compressor, set_limiter), a camera (set_camera,
camera_action) or an M/E's transition style or fade to black switch
(set_rates). Registered once for the integration, not per switcher.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .camera import CAMERA_ACTIONS, CAMERA_VALUES, DETAIL_OPTIONS
from .const import DOMAIN


def _range(low: float, high: float) -> vol.All:
    return vol.All(vol.Coerce(float), vol.Range(min=low, max=high))


def _rate() -> vol.All:
    return vol.All(vol.Coerce(int), vol.Range(min=1, max=250))


# Action -> (method on the target entity, fields)
SERVICES: dict[str, tuple[str, dict[Any, Any]]] = {
    "set_audio": (
        "async_set_audio",
        {
            vol.Optional("fader"): _range(-100, 10),
            vol.Optional("pan"): _range(-100, 100),
            vol.Optional("gain"): _range(-100, 6),
            vol.Optional("delay"): vol.All(vol.Coerce(int), vol.Range(min=0, max=255)),
            vol.Optional("eq"): cv.boolean,
            vol.Optional("eq_gain"): _range(-20, 20),
            vol.Optional("makeup_gain"): _range(0, 20),
        },
    ),
    "set_compressor": (
        "async_set_compressor",
        {
            vol.Optional("enabled"): cv.boolean,
            vol.Optional("threshold"): _range(-50, 0),
            vol.Optional("ratio"): _range(1.2, 20),
            vol.Optional("attack"): _range(0.7, 100),
            vol.Optional("hold"): _range(0, 4000),
            vol.Optional("release"): _range(50, 4000),
        },
    ),
    "set_expander": ("async_set_expander", {vol.Required("enabled"): cv.boolean}),
    "set_limiter": (
        "async_set_limiter",
        {
            vol.Optional("enabled"): cv.boolean,
            vol.Optional("threshold"): _range(-30, 0),
            vol.Optional("attack"): _range(0.7, 30),
            vol.Optional("hold"): _range(0, 4000),
            vol.Optional("release"): _range(50, 4000),
        },
    ),
    "set_camera": (
        "async_set_camera",
        {
            **{
                vol.Optional(value.key): _range(value.minimum, value.maximum)
                for value in CAMERA_VALUES
            },
            vol.Optional("detail"): vol.In(list(DETAIL_OPTIONS)),
        },
    ),
    "camera_action": (
        "async_camera_action",
        {vol.Required("action"): vol.In([action.key for action in CAMERA_ACTIONS])},
    ),
    "set_rates": (
        "async_set_rates",
        {vol.Optional("transition_rate"): _rate(), vol.Optional("fade_to_black_rate"): _rate()},
    ),
}


def _error(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders
    )


def _targets(hass: HomeAssistant, call: ServiceCall, method: str) -> list[Any]:
    """The entities the action is aimed at, each checked for this action."""
    registry = er.async_get(hass)
    targets = []
    for entity_id in call.data.get(ATTR_ENTITY_ID, []):
        entry = registry.async_get(entity_id)
        config_entry = (
            hass.config_entries.async_get_entry(entry.config_entry_id)
            if entry is not None and entry.platform == DOMAIN and entry.config_entry_id
            else None
        )
        if config_entry is None:
            raise _error("wrong_target", entity_id=entity_id, action=call.service)
        if config_entry.state is not ConfigEntryState.LOADED:
            raise _error("not_loaded", entity_id=entity_id)
        hub = config_entry.runtime_data
        if hub.monitor_only:
            raise _error("monitor_only_action", entity_id=entity_id)
        target = hub.anchors.get(entry.unique_id)
        if target is None or not hasattr(target, method):
            raise _error("wrong_target", entity_id=entity_id, action=call.service)
        targets.append(target)
    if not targets:
        raise _error("no_target", action=call.service)
    return targets


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""

    async def handle(call: ServiceCall) -> None:
        method, _fields = SERVICES[call.service]
        values = {key: value for key, value in call.data.items() if key != ATTR_ENTITY_ID}
        if not values:
            raise _error("nothing_to_set", action=call.service)
        for target in _targets(hass, call, method):
            await getattr(target, method)(**values)

    for name, (_method, fields) in SERVICES.items():
        hass.services.async_register(
            DOMAIN, name, handle, schema=cv.make_entity_service_schema(fields)
        )

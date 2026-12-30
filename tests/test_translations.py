"""Names, icons and messages come from the translation files."""

from __future__ import annotations

import json
from pathlib import Path
import re
import string
from typing import Any

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.blackmagic_atem.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import MINI_UID, PS4K_UID, FakeClient

INTEGRATION = Path(__file__).parents[1] / "custom_components" / DOMAIN
STRINGS = json.loads((INTEGRATION / "strings.json").read_text(encoding="utf-8"))
ICONS = json.loads((INTEGRATION / "icons.json").read_text(encoding="utf-8"))
# Device classes give their own icon; these keys need none in icons.json.
DEVICE_CLASS_ICONS = {
    ("binary_sensor", "connection"),
    ("binary_sensor", "power_supply"),
    ("binary_sensor", "power_supply_n"),
}


def _keys(data: dict[str, Any], prefix: str = "") -> set[str]:
    found = set()
    for key, value in data.items():
        found.add(prefix + key)
        if isinstance(value, dict):
            found |= _keys(value, f"{prefix}{key}.")
    return found


def _placeholders(text: str) -> set[str]:
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def _resolve(data: Any) -> Any:
    """The strings file with its [%key:...%] references filled in, as en.json has it."""
    if isinstance(data, dict):
        return {key: _resolve(value) for key, value in data.items()}
    match = re.fullmatch(rf"\[%key:component::{DOMAIN}::([a-z0-9_:]+)%\]", data)
    if not match:
        return data
    value: Any = STRINGS
    for part in match.group(1).split("::"):
        value = value[part]
    assert not value.startswith("[%key:"), "references go one level deep"
    return value


def test_translation_files_match() -> None:
    """English is the strings file; Dutch has every key and the same placeholders."""
    english = json.loads((INTEGRATION / "translations" / "en.json").read_text(encoding="utf-8"))
    dutch = json.loads((INTEGRATION / "translations" / "nl.json").read_text(encoding="utf-8"))
    # Home Assistant reads en.json at runtime, so it holds the text, not references.
    assert "[%key:" not in json.dumps(english)
    assert english == _resolve(STRINGS)
    assert _keys(dutch) == _keys(STRINGS)

    def walk(en: Any, nl: Any, path: str) -> None:
        if isinstance(en, dict):
            for key in en:
                walk(en[key], nl[key], f"{path}.{key}")
        else:
            assert _placeholders(en) == _placeholders(nl), path

    walk(english, dutch, "")


def test_icons_match_translation_keys() -> None:
    """Every entity name has an icon (or a device class), and no icon is orphaned."""
    named = {
        (domain, key)
        for domain, keys in STRINGS["entity"].items()
        for key, value in keys.items()
        if "name" in value
    }
    iconed = {(d, k) for d, keys in ICONS["entity"].items() for k in keys}
    assert iconed <= named
    assert named - iconed == DEVICE_CLASS_ICONS
    for domain, keys in ICONS["entity"].items():
        for key, icon in keys.items():
            assert re.fullmatch(r"mdi:[a-z0-9-]+", icon["default"]), key
            states = STRINGS["entity"][domain][key].get("state", {})
            for state in icon.get("state", {}):
                # Icons for states the entity can have.
                assert state in states or state in ("on", "off"), (key, state)


def test_exceptions_have_messages() -> None:
    """Every translation key raised in the code has a message."""
    code = "\n".join(path.read_text(encoding="utf-8") for path in INTEGRATION.glob("*.py"))
    raised = set(re.findall(r'translation_key="([a-z_]+)"', code))
    raised |= set(re.findall(r'_refused\("([a-z_]+)"', code))
    raised |= set(re.findall(r'_error\(\s*"([a-z_]+)"', code))
    exceptions = set(STRINGS["exceptions"])
    assert raised - {"sections", "camera_tally"} <= exceptions
    assert exceptions <= raised


@pytest.mark.parametrize(
    ("capture", "uid", "monitor_only"),
    [
        ("mini_extreme", MINI_UID, False),
        ("mini_extreme", MINI_UID, True),
        ("production_studio_4k", PS4K_UID, False),
        ("production_studio_4k", PS4K_UID, True),
    ],
)
async def test_every_entity_is_translated(
    hass: HomeAssistant, capture: str, uid: str, monitor_only: bool
) -> None:
    """All sections: each entity has a translated name with its placeholders filled in."""
    FakeClient.capture = capture
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM",
        data={"host": "192.0.2.10", "port": 9910},
        options={
            "sections": ["switching", "media", "audio", "camera"],
            "cameras": ["1", "2"],
            "monitor_only": monitor_only,
        },
        unique_id=uid,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entries = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entries) > 50
    for registered in entries:
        key = registered.translation_key
        assert key, registered.entity_id
        assert "name" in STRINGS["entity"][registered.domain][key], registered.entity_id
        assert registered.original_icon is None, registered.entity_id  # icons.json
        name = registered.original_name
        assert name and "{" not in name, registered.entity_id
        state = hass.states.get(registered.entity_id)
        if state is not None:
            assert "{" not in state.name

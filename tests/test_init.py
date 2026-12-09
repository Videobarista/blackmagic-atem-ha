"""Tests for setup, entities, reconnecting and the mixer message entity."""

from __future__ import annotations

from datetime import timedelta
import struct
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.blackmagic_atem.atem import commands
from custom_components.blackmagic_atem.const import CONF_SECTIONS, DOMAIN, EVENT_MIXER_MESSAGE
from custom_components.blackmagic_atem.diagnostics import async_get_config_entry_diagnostics
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import MINI_UID, FakeClient


@pytest.fixture(autouse=True)
def fast_timers() -> Any:
    """Make reconnects and update bundling instant."""
    with (
        patch("custom_components.blackmagic_atem.hub.RECONNECT_MIN_DELAY", 0.01),
        patch("custom_components.blackmagic_atem.hub.UPDATE_BUNDLE_DELAY", 0),
    ):
        yield


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Entity id from the unique id suffix."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{MINI_UID}_{key}")
    assert found is not None, f"no {platform} entity for {key}"
    return found


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> FakeClient:
    """Set up the entry and return the hub's client."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data.client


async def flush(hass: HomeAssistant) -> None:
    """Let the bundled update run."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()


async def test_setup_creates_entities(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The Mini Extreme capture gives the expected entities and states."""
    await setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    program = hass.states.get(entity_id(hass, "select", "me1_program"))
    assert program.state == "Input 1"
    assert "Color Bars" in program.attributes["options"]
    aux1 = hass.states.get(entity_id(hass, "select", "aux1"))
    assert aux1.state == "Program"
    # "Input 2 Direct" may only go to AUX 2 on this model.
    assert "Input 2 Direct" not in aux1.attributes["options"]
    assert (
        "Input 2 Direct" in hass.states.get(entity_id(hass, "select", "aux2")).attributes["options"]
    )

    assert hass.states.get(entity_id(hass, "binary_sensor", "connection")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "binary_sensor", "power_supply1")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "switch", "me1_key4")).state == STATE_OFF
    assert hass.states.get(entity_id(hass, "switch", "dsk2")).state == STATE_OFF
    assert hass.states.get(entity_id(hass, "sensor", "model")).state == "ATEM Mini Extreme"
    assert hass.states.get(entity_id(hass, "sensor", "video_mode")).state == "1080p24"
    assert hass.states.get(entity_id(hass, "sensor", "streaming")).state == "idle"
    assert hass.states.get(entity_id(hass, "sensor", "recording")).state == "idle"
    assert hass.states.get(entity_id(hass, "sensor", "macro_running")).state == "idle"
    assert hass.states.get(entity_id(hass, "sensor", "me1_next_transition")).state == "Background"
    assert hass.states.get(entity_id(hass, "sensor", "me1_transition_style")).state == "mix"
    assert hass.states.get(entity_id(hass, "button", "macro1")).name.endswith("Macro 001 Macro 1")
    # Multiview windows exist but are disabled by default.
    mv = er.async_get(hass).async_get(entity_id(hass, "select", "mv1_window1"))
    assert mv.disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_commands(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Entity actions send the right commands; echoes update the state."""
    client = await setup(hass, mock_config_entry)
    program = entity_id(hass, "select", "me1_program")
    await hass.services.async_call(
        "select", "select_option", {"entity_id": program, "option": "Color Bars"}, blocking=True
    )
    assert client.sent[-1] == commands.program_input(0, 1000)
    client.push("PrgI", bytes([0, 0]) + struct.pack(">H", 1000))
    await flush(hass)
    assert hass.states.get(program).state == "Color Bars"

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "aux3"), "option": "Black"},
        blocking=True,
    )
    assert client.sent[-1] == commands.aux_source(2, 0)
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "me1_preview"), "option": "Black"},
        blocking=True,
    )
    assert client.sent[-1] == commands.preview_input(0, 0)

    for key, expected in (
        ("me1_cut", commands.cut(0)),
        ("me1_auto", commands.auto_transition(0)),
        ("macro1", commands.macro_run(0)),
        ("macro_stop", commands.macro_stop()),
    ):
        await hass.services.async_call(
            "button", "press", {"entity_id": entity_id(hass, "button", key)}, blocking=True
        )
        assert client.sent[-1] == expected

    for service, key, expected in (
        ("turn_on", "me1_key1", commands.keyer_on_air(0, 0, True)),
        ("turn_off", "me1_key1", commands.keyer_on_air(0, 0, False)),
        ("turn_on", "dsk1", commands.dsk_on_air(0, True)),
        ("turn_off", "dsk1", commands.dsk_on_air(0, False)),
        ("turn_on", "me1_fade_to_black", commands.fade_to_black(0)),
    ):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id(hass, "switch", key)}, blocking=True
        )
        assert client.sent[-1] == expected

    # Fade to black only toggles when the state differs.
    sent = len(client.sent)
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", "me1_fade_to_black")},
        blocking=True,
    )
    assert len(client.sent) == sent
    client.push("FtbS", bytes([0, 1, 0, 0]))
    await flush(hass)
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": entity_id(hass, "switch", "me1_fade_to_black")},
        blocking=True,
    )
    assert client.sent[-1] == commands.fade_to_black(0)
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": entity_id(hass, "switch", "me1_fade_to_black")},
        blocking=True,
    )
    assert len(client.sent) == sent + 1

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "mv1_window3"), "option": "Black"},
        blocking=False,
    )


async def test_mixer_message(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """A Warn text becomes the mixer message entity and an event, not a log error."""
    client = await setup(hass, mock_config_entry)
    events = async_capture_events(hass, EVENT_MIXER_MESSAGE)
    client.push("Warn", b"DVE unavailable\0\0\0")
    await flush(hass)
    state = hass.states.get(entity_id(hass, "sensor", "mixer_message"))
    assert state.state == "DVE unavailable"
    assert state.attributes["count"] == 1
    assert events[0].data["message"] == "DVE unavailable"


async def test_transition_and_macro_updates(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """In-transition, running macro and next transition follow the switcher."""
    client = await setup(hass, mock_config_entry)
    client.push("TrPs", bytes([0, 1, 10, 0, 0x10, 0, 0, 0]))
    client.push("MRPr", bytes([1, 0, 0, 0]))
    client.push("TrSS", bytes([0, 3, 6, 0, 0]))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "binary_sensor", "me1_in_transition")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "sensor", "macro_running")).state == "Macro 1"
    assert (
        hass.states.get(entity_id(hass, "sensor", "me1_next_transition")).state == "Key 1 + Key 2"
    )
    assert hass.states.get(entity_id(hass, "sensor", "me1_transition_style")).state == "dve"


async def test_new_macro_adds_button(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A macro recorded on the switcher gets a button without a reload."""
    client = await setup(hass, mock_config_entry)
    name = b"Opening"
    client.push("MPrp", struct.pack(">HBBHH", 9, 1, 0, len(name), 0) + name)
    await flush(hass)
    assert hass.states.get(entity_id(hass, "button", "macro10")).name.endswith("Macro 010 Opening")
    # Deleted again: the button stays but is unavailable.
    client.push("MPrp", struct.pack(">HBBHH", 9, 0, 0, 0, 0))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "button", "macro10")).state == STATE_UNAVAILABLE


async def test_disconnect_and_reconnect(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Losing the switcher makes entities unavailable until it is back."""
    client = await setup(hass, mock_config_entry)
    program = entity_id(hass, "select", "me1_program")
    FakeClient.reachable = False
    client.drop("switched off")
    await hass.async_block_till_done()
    assert hass.states.get(program).state == STATE_UNAVAILABLE
    assert hass.states.get(entity_id(hass, "binary_sensor", "connection")).state == STATE_OFF
    # The model is known from the snapshot.
    assert hass.states.get(entity_id(hass, "sensor", "model")).state == "ATEM Mini Extreme"

    FakeClient.reachable = True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert client.connected
    assert hass.states.get(program).state == "Input 1"


async def test_setup_while_switcher_is_off(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """With a stored snapshot, setup succeeds offline and reconnects later."""
    await setup(hass, mock_config_entry)
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert f"{DOMAIN}.{mock_config_entry.entry_id}" in hass_storage

    FakeClient.reachable = False
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    program = entity_id(hass, "select", "me1_program")
    assert hass.states.get(program).state == STATE_UNAVAILABLE

    FakeClient.reachable = True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert hass.states.get(program).state == "Input 1"


async def test_refused_while_reconnecting(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, caplog: pytest.LogCaptureFixture
) -> None:
    """No free client slot: one warning, still retrying."""
    from custom_components.blackmagic_atem.atem import AtemRefusedError

    client = await setup(hass, mock_config_entry)
    FakeClient.error = AtemRefusedError(3)
    client.drop()
    for _ in range(3):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=120))
        await hass.async_block_till_done()
    assert caplog.text.count("refused the connection") == 1
    FakeClient.error = None


async def test_setup_never_reached(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Without a snapshot and without the switcher, setup is retried later."""
    FakeClient.reachable = False
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_layout_change_reloads(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A different number of outputs after reconnecting rebuilds the entities."""
    client = await setup(hass, mock_config_entry)
    with patch.object(hass.config_entries, "async_schedule_reload") as reload:
        client.push("_MeC", bytes([0, 2]))
        await hass.async_block_till_done()
    reload.assert_called_once_with(mock_config_entry.entry_id)


async def test_no_sections(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Without the switching section only the always-on entities exist."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=mock_config_entry.title,
        data=dict(mock_config_entry.data),
        options={CONF_SECTIONS: []},
        unique_id=MINI_UID,
    )
    await setup(hass, entry)
    registry = er.async_get(hass)
    platforms = {e.domain for e in registry.entities.values()}
    assert platforms == {"binary_sensor", "sensor"}


async def test_options_change_reloads(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Changing sections reloads the entry."""
    await setup(hass, mock_config_entry)
    hass.config_entries.async_update_entry(mock_config_entry, options={CONF_SECTIONS: []})
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert er.async_get(hass).async_get_entity_id("select", DOMAIN, f"{MINI_UID}_aux1") is not None


async def test_send_while_disconnected(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A command without a session raises a clear error."""
    from homeassistant.exceptions import HomeAssistantError

    client = await setup(hass, mock_config_entry)
    client._connected = False
    with pytest.raises(HomeAssistantError):
        await mock_config_entry.runtime_data.async_send(commands.cut(0))


async def test_production_studio(hass: HomeAssistant) -> None:
    """Two M/Es, two power supplies (one connected), no streaming."""
    FakeClient.capture = "production_studio_4k"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM 2 M/E Production Studio 4K",
        data={"host": "192.0.2.11", "port": 9910},
        unique_id="7c2e0d080c80",
    )
    await setup(hass, entry)
    registry = er.async_get(hass)

    def state(platform: str, key: str) -> str:
        found = registry.async_get_entity_id(platform, DOMAIN, f"7c2e0d080c80_{key}")
        assert found
        return hass.states.get(found).state

    assert state("select", "me2_program") == "Input 5"
    assert state("binary_sensor", "power_supply1") == STATE_OFF
    assert state("binary_sensor", "power_supply2") == STATE_ON
    assert state("switch", "me1_key2") == STATE_ON
    assert state("sensor", "me2_next_transition") == "Key 1"
    assert registry.async_get_entity_id("sensor", DOMAIN, "7c2e0d080c80_streaming") is None


async def test_diagnostics(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Diagnostics redact the address and include the capabilities."""
    await setup(hass, mock_config_entry)
    data = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert data["entry"]["data"]["host"] == "**REDACTED**"
    assert data["capabilities"]["mix_effects"] == 1
    assert data["connected"] is True


async def test_unload(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Unloading closes the session."""
    client = await setup(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert not client.connected


async def test_remove_entry_deletes_storage(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """Removing the entry also removes the stored capabilities."""
    await setup(hass, mock_config_entry)
    await hass.async_block_till_done()
    key = f"{DOMAIN}.{mock_config_entry.entry_id}"
    assert key in hass_storage
    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage

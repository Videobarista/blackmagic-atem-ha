"""Tests for setup, entities, reconnecting and the mixer message entity."""

from __future__ import annotations

import asyncio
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
    """Make reconnects, update bundling and start checks instant."""
    with (
        patch("custom_components.blackmagic_atem.hub.RECONNECT_MIN_DELAY", 0.01),
        patch("custom_components.blackmagic_atem.hub.UPDATE_BUNDLE_DELAY", 0),
        patch("custom_components.blackmagic_atem.switch.START_TIMEOUT", 0.05),
        patch("custom_components.blackmagic_atem.hub.STREAM_CONNECT_TIMEOUT", 0.05),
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
    assert hass.states.get(entity_id(hass, "select", "me1_style")).state == "mix"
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
    assert hass.states.get(entity_id(hass, "sensor", "mixer_message")).state == "Ready"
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
    assert hass.states.get(entity_id(hass, "select", "me1_style")).state == "dve"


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

    client.push("Warn", b"DVE unavailable")
    FakeClient.reachable = True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()
    assert client.connected
    assert hass.states.get(program).state == "Input 1"
    assert hass.states.get(entity_id(hass, "sensor", "mixer_message")).state == "Ready"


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
    # Streaming and recording switches are always there on models that have them.
    assert platforms == {"binary_sensor", "sensor", "switch"}


async def test_options_change_reloads(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Turning on audio and media in the options adds their entities after the reload."""
    await setup(hass, mock_config_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("select", DOMAIN, f"{MINI_UID}_media_player1") is None
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SECTIONS: ["switching", "audio", "media"]}
    )
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert registry.async_get_entity_id("select", DOMAIN, f"{MINI_UID}_media_player1")

    # Switching a section off removes its sub-device and entities.
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SECTIONS: ["media"]})
    await hass.async_block_till_done()
    assert registry.async_get_entity_id("select", DOMAIN, f"{MINI_UID}_me1_program") is None
    from homeassistant.helpers import device_registry as dr

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    assert len(devices) == 1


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


async def test_streaming_recording_and_address(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """On air and record switches, their status, the IP address and the device serial."""
    client = await setup(hass, mock_config_entry)
    assert hass.states.get(entity_id(hass, "switch", "streaming_switch")).state == STATE_OFF
    assert hass.states.get(entity_id(hass, "switch", "recording_switch")).state == STATE_OFF
    recording = hass.states.get(entity_id(hass, "sensor", "recording"))
    assert recording.state == "idle"
    assert recording.attributes["disk_status"] == "no_media"
    assert hass.states.get(entity_id(hass, "sensor", "recording_time_left")).state == "unknown"
    address = hass.states.get(entity_id(hass, "sensor", "address"))
    assert address.state == "192.0.2.10"
    assert address.attributes["unique_id"] == MINI_UID
    from homeassistant.helpers import device_registry as dr

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), mock_config_entry.entry_id)
    # One device; sections are grouped by entity name.
    assert len(devices) == 1
    assert devices[0].serial_number == MINI_UID
    program = hass.states.get(entity_id(hass, "select", "me1_program"))
    assert program.name == "ATEM Mini Extreme Switching ME1 Program"

    for service, key, expected in (
        ("turn_on", "streaming_switch", commands.streaming(True)),
        ("turn_off", "streaming_switch", commands.streaming(False)),
        ("turn_off", "recording_switch", commands.recording(False)),
    ):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id(hass, "switch", key)}, blocking=True
        )
        assert client.sent[-1] == expected
    await flush(hass)
    # The switcher stayed silent: the integration says so.
    message = entity_id(hass, "sensor", "mixer_message")
    assert hass.states.get(message).state == "Streaming did not start"

    # Without a usable disk, Record is not sent and the reason is shown.
    record = {"entity_id": entity_id(hass, "switch", "recording_switch")}
    sent = len(client.sent)
    await hass.services.async_call("switch", "turn_on", record, blocking=True)
    await flush(hass)
    assert len(client.sent) == sent
    assert hass.states.get(message).state == "Cannot record: no disk"
    client.push("RTMS", struct.pack(">HHI", 0x0010, 0, 0))
    await hass.services.async_call("switch", "turn_on", record, blocking=True)
    await flush(hass)
    assert hass.states.get(message).state == "Cannot record: disk not formatted"
    client.push("RTMS", struct.pack(">HHI", 0x0002, 0, 0))
    await hass.services.async_call("switch", "turn_on", record, blocking=True)
    assert client.sent[-1] == commands.recording(True)
    await flush(hass)
    assert hass.states.get(message).state == "Recording did not start"
    client.push("StRS", struct.pack(">HH", 0x0011, 0))
    stream = {"entity_id": entity_id(hass, "switch", "streaming_switch")}
    await hass.services.async_call("switch", "turn_on", stream, blocking=True)
    await flush(hass)
    assert hass.states.get(message).state == "Streaming did not start: invalid state"

    # A formatted disk, then recording; streaming connects.
    disk = struct.pack(">II", 301, 7200) + struct.pack(">H", 4) + b"SSD".ljust(64, b"\0")
    client.push("RTMD", disk)
    client.push("RTMS", struct.pack(">HHI", 0x0003, 0, 7200))
    client.push("StRS", struct.pack(">HH", 0x0002, 0))
    await flush(hass)
    recording = hass.states.get(entity_id(hass, "sensor", "recording"))
    assert recording.state == "recording"
    assert recording.attributes["disk_status"] == "none"
    assert recording.attributes["disks"] == [{"name": "SSD", "status": ["active"]}]
    assert hass.states.get(entity_id(hass, "sensor", "recording_time_left")).state == "120.0"
    assert hass.states.get(entity_id(hass, "switch", "recording_switch")).state == STATE_ON
    assert hass.states.get(entity_id(hass, "sensor", "streaming")).state == "connecting"
    assert hass.states.get(entity_id(hass, "switch", "streaming_switch")).state == STATE_ON
    client.push("RTMD", struct.pack(">II", 301, 0) + struct.pack(">H", 0x20) + bytes(64))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "sensor", "recording")).attributes["disks"] == []


async def test_audio_and_media_fairlight(hass: HomeAssistant) -> None:
    """Fairlight AFV per source (dual mono split L/R) and media players with stills."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM Mini Extreme",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["audio", "media"]},
        unique_id=MINI_UID,
    )
    client = await setup(hass, entry)
    left = hass.states.get(entity_id(hass, "select", "audio_1_256"))
    assert left.name.endswith("Audio Input 1 L")
    assert left.state == "afv"
    assert left.attributes["options"] == ["off", "on", "afv"]
    mic = hass.states.get(entity_id(hass, "select", "audio_1301_65280"))
    assert mic.name.endswith("Audio Mic 1")
    assert mic.attributes["options"] == ["off", "on"]
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "audio_1_256"), "option": "afv"},
        blocking=True,
    )
    assert client.sent[-1] == commands.fairlight_mix_option(1, -256, 4)

    player = hass.states.get(entity_id(hass, "select", "media_player1"))
    assert player.state == "Still 01 Still 1"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "media_player2"), "option": "Still 03 Still 3"},
        blocking=True,
    )
    assert client.sent[-1] == commands.media_player_still(1, 2)
    client.push("MPCS", bytes([0, 1]) + b"Intro".ljust(64, b"\0") + bytes(2))
    client.push("MPCE", bytes([1, 2, 0, 0]))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "select", "media_player2")).state == "Clip 1 Intro"
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "media_player1"), "option": "Clip 1 Intro"},
        blocking=True,
    )
    assert client.sent[-1] == commands.media_player_clip(0, 0)


async def test_audio_classic(hass: HomeAssistant) -> None:
    """Classic audio: video inputs with AFV, XLR/RCA only on/off, media players."""
    FakeClient.capture = "production_studio_4k"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM 2 M/E Production Studio 4K",
        data={"host": "192.0.2.11", "port": 9910},
        options={CONF_SECTIONS: ["audio"]},
        unique_id="7c2e0d080c80",
    )
    client = await setup(hass, entry)
    registry = er.async_get(hass)

    def state(key: str) -> Any:
        found = registry.async_get_entity_id("select", DOMAIN, f"7c2e0d080c80_{key}")
        assert found
        return hass.states.get(found)

    assert state("audio_1").state == "on"
    assert state("audio_1").name.endswith("Audio Input 1")
    assert state("audio_2001").name.endswith("Audio Media Player 1")
    assert state("audio_2001").state == "afv"
    assert state("audio_1001").name.endswith("Audio XLR")
    assert state("audio_1001").attributes["options"] == ["off", "on"]
    assert state("audio_1201").name.endswith("Audio RCA")
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": state("audio_1").entity_id, "option": "afv"},
        blocking=True,
    )
    assert client.sent[-1] == commands.classic_audio_mix_option(1, 2)
    client.push("AMIP", struct.pack(">HB", 1, 0) + bytes(3) + struct.pack(">HB", 1, 2) + bytes(5))
    await flush(hass)
    assert state("audio_1").state == "afv"


async def test_old_section_devices_are_removed(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The per-section sub-devices of v0.2.1 disappear; their entities move to the switcher."""
    from homeassistant.helpers import device_registry as dr

    mock_config_entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    old = registry.async_get_or_create(
        config_entry_id=mock_config_entry.entry_id,
        identifiers={(DOMAIN, f"{MINI_UID}_switching")},
        name="ATEM Mini Extreme Switching",
    )
    entities = er.async_get(hass)
    entities.async_get_or_create(
        "select",
        DOMAIN,
        f"{MINI_UID}_me1_program",
        device_id=old.id,
        config_entry=mock_config_entry,
    )
    entities.async_get_or_create(
        "button", DOMAIN, f"{MINI_UID}_macro77", config_entry=mock_config_entry
    )
    await setup(hass, mock_config_entry)
    devices = dr.async_entries_for_config_entry(registry, mock_config_entry.entry_id)
    assert [d.identifiers for d in devices] == [{(DOMAIN, MINI_UID)}]
    assert entities.async_get(entity_id(hass, "select", "me1_program")).device_id == devices[0].id
    # A macro that no longer exists is cleaned up.
    assert entities.async_get_entity_id("button", DOMAIN, f"{MINI_UID}_macro77") is None


async def test_stream_and_record_remarks(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Problems the switcher stays silent about show up in the mixer message."""
    client = await setup(hass, mock_config_entry)
    message = entity_id(hass, "sensor", "mixer_message")

    async def remark() -> str:
        await flush(hass)
        return hass.states.get(message).state

    # A stream that never connects (as the real switcher does without a working stream).
    client.push("StRS", struct.pack(">HH", 0x0002, 0))
    await asyncio.sleep(0.1)
    assert (await remark()).startswith("Streaming is still connecting after")
    client.push("StRS", struct.pack(">HH", 0x0004, 0))
    assert await remark() == "Streaming connected"
    client.push("StRS", struct.pack(">HH", 0x0002, 0))
    assert await remark() == "Streaming connection lost; the switcher keeps reconnecting"
    client.push("StRS", struct.pack(">HH", 0x0004, 0))
    assert await remark() == "Streaming connected"
    client.push("StRS", struct.pack(">HH", 0x0001, 0))
    assert await remark() == "Streaming connected"
    # A normal start says nothing; an error does.
    client.push("StRS", struct.pack(">HH", 0x0004, 0))
    client.push("StRS", struct.pack(">HH", 0x0001, 0))
    client.push("StRS", struct.pack(">HH", 0x8001, 0))
    assert await remark() == "Streaming error: unknown"

    # Disk problems while recording.
    client.push("RTMS", struct.pack(">HHI", 0x0003, 0, 600))
    assert await remark() == "Streaming error: unknown"
    client.push("RTMS", struct.pack(">HHI", 0x0023, 0, 600))
    assert await remark() == "Recording: disk too slow (dropping frames)"
    client.push("RTMS", struct.pack(">HHI", 0x0004, 0, 0))
    assert await remark() == "Recording stopped: disk full"
    # Inserting an unformatted disk while not recording is no remark.
    client.push("RTMS", struct.pack(">HHI", 0x0010, 0, 0))
    assert await remark() == "Recording stopped: disk full"

    # A lost session cancels the pending remark; after the reconnect the
    # current state is the new baseline.
    client.push("StRS", struct.pack(">HH", 0x0002, 0))
    client.drop()
    await asyncio.sleep(0.2)
    await flush(hass)
    assert client.connected
    assert hass.states.get(message).state == "Ready"


async def test_transition_and_fade_rates(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Rate of the selected transition style and the fade to black rate, in frames."""
    client = await setup(hass, mock_config_entry)
    rate_id = entity_id(hass, "number", "me1_transition_rate")
    rate = hass.states.get(rate_id)
    assert rate.state == "25"
    assert rate.attributes["unit_of_measurement"] == "frames"
    assert rate.attributes["duration"] == "1:01"  # 1080p24
    assert rate.attributes["style"] == "mix"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": rate_id, "value": 30}, blocking=True
    )
    assert client.sent[-1] == commands.transition_rate(0, 0, 30)
    # A stinger has no rate; a wipe has its own.
    client.push("TrSS", bytes([0, 4, 1, 0]))
    await flush(hass)
    assert hass.states.get(rate_id).state == STATE_UNAVAILABLE
    client.push("TrSS", bytes([0, 2, 1, 0]))
    client.push("TWpP", bytes([0, 50]) + bytes(18))
    await flush(hass)
    assert hass.states.get(rate_id).state == "50"
    assert hass.states.get(rate_id).attributes["duration"] == "2:02"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": rate_id, "value": 12}, blocking=True
    )
    assert client.sent[-1] == commands.transition_rate(0, 2, 12)

    ftb_id = entity_id(hass, "number", "me1_ftb_rate")
    assert hass.states.get(ftb_id).state == "25"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": ftb_id, "value": 12}, blocking=True
    )
    assert client.sent[-1] == commands.fade_to_black_rate(0, 12)
    client.push("FtbP", bytes([0, 12, 0, 0]))
    await flush(hass)
    assert hass.states.get(ftb_id).state == "12"


async def test_stream_statistics(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Bitrate and cache use while streaming, zero otherwise."""
    client = await setup(hass, mock_config_entry)
    bitrate = entity_id(hass, "sensor", "stream_bitrate")
    cache = entity_id(hass, "sensor", "stream_cache")
    assert float(hass.states.get(bitrate).state) == 0
    client.push("SRSS", struct.pack(">IH", 6_000_000, 12) + bytes(2))
    await flush(hass)
    assert float(hass.states.get(bitrate).state) == 0
    client.push("StRS", struct.pack(">HH", 0x0004, 0))
    await flush(hass)
    assert float(hass.states.get(bitrate).state) == 6.0
    assert hass.states.get(bitrate).attributes["unit_of_measurement"] == "Mbit/s"
    assert hass.states.get(cache).state == "12"


def camera_entry(cameras: list[str], shading: bool) -> MockConfigEntry:
    """A Mini Extreme entry with the camera section."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="ATEM Mini Extreme",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["switching", "camera"], "cameras": cameras, "shading": shading},
        unique_id=MINI_UID,
    )


async def test_camera_control(hass: HomeAssistant) -> None:
    """Camera values show what the switcher last saw and send absolute values."""
    client = await setup(hass, camera_entry(["1", "2"], True))

    def state(platform: str, key: str) -> str:
        return hass.states.get(entity_id(hass, platform, key)).state

    async def set_value(key: str, value: float) -> bytes:
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", key), "value": value},
            blocking=True,
        )
        return client.sent[-1]

    assert state("number", "camera1_iris") == "0"
    assert state("number", "camera1_white_balance") == "5150"
    assert state("number", "camera1_tint") == "0"
    assert state("number", "camera1_shutter") == "50"
    assert state("number", "camera1_gain") == "0"
    assert state("number", "camera1_lift_y") == "0.21"
    assert state("number", "camera1_gain_y") == "1.0"
    assert state("number", "camera1_saturation") == "100"
    assert state("number", "camera1_contrast") == "100"
    assert state("number", "camera1_hue") == "0"
    assert state("select", "camera1_detail") == "low"
    name = hass.states.get(entity_id(hass, "number", "camera1_iris")).name
    assert name == "ATEM Mini Extreme Camera 1 Iris"
    lift_r = er.async_get(hass).async_get(entity_id(hass, "number", "camera1_lift_r"))
    assert lift_r.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    assert await set_value("camera1_iris", 50) == commands.camera_control(1, 0, 3, 0x80, (1024,))
    assert await set_value("camera1_tint", 10) == commands.camera_control(1, 1, 2, 2, (5150, 10))
    assert await set_value("camera1_shutter", 60) == commands.camera_control(1, 1, 5, 3, (16667,))
    assert await set_value("camera1_lift_y", 0.5) == commands.camera_control(
        1, 8, 0, 0x80, (0, 0, 0, 1024)
    )
    assert await set_value("camera1_gain", 6) == commands.camera_control(1, 1, 13, 1, (6,))
    # A value never reported starts from the defaults.
    client.state.cameras[2].pop((8, 6), None)
    assert await set_value("camera2_hue", 90) == commands.camera_control(
        2, 8, 6, 0x80, (1024, 2048)
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity_id(hass, "select", "camera1_detail"), "option": "high"},
        blocking=True,
    )
    assert client.sent[-1] == commands.camera_control(1, 1, 8, 1, (3,))
    for key, expected in (
        ("camera1_auto_focus", commands.camera_control(1, 0, 1, 0)),
        ("camera2_reset_shading", commands.camera_control(2, 8, 7, 0)),
    ):
        await hass.services.async_call(
            "button", "press", {"entity_id": entity_id(hass, "button", key)}, blocking=True
        )
        assert client.sent[-1] == expected

    # The switcher's echo updates the entity.
    client.push("CCdP", bytes([1, 0, 3, 0x80, 0, 0, 0, 1]) + bytes(8) + b"\x04\x00" + bytes(6))
    await flush(hass)
    assert state("number", "camera1_iris") == "50"
    client.push("CCdP", bytes([1, 1, 8, 1, 0, 1]) + bytes(10) + b"\x07" + bytes(7))
    await flush(hass)
    assert state("select", "camera1_detail") == "unknown"
    client.state.cameras[1].pop((1, 5))
    client.push("CCdP", bytes([1, 1, 2, 2, 0, 0, 0, 1]) + bytes(8) + b"\x15\x7c" + bytes(6))
    await flush(hass)
    assert state("number", "camera1_shutter") == "unknown"
    assert state("number", "camera1_tint") == "unknown"


async def test_camera_without_shading(hass: HomeAssistant) -> None:
    """Without shading only the basic camera controls exist; names sort from 10 cameras on."""
    await setup(hass, camera_entry(["1", "12"], False))
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("number", DOMAIN, f"{MINI_UID}_camera1_lift_y") is None
    assert (
        registry.async_get_entity_id("button", DOMAIN, f"{MINI_UID}_camera1_reset_shading") is None
    )
    name = hass.states.get(entity_id(hass, "number", "camera12_focus")).name
    assert name == "ATEM Mini Extreme Camera 12 Focus"
    assert hass.states.get(entity_id(hass, "number", "camera1_focus")).name.endswith(
        "Camera 01 Focus"
    )


async def test_options_flow_cameras_loaded(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """With the switcher running, cameras are offered with their input names."""
    await setup(hass, mock_config_entry)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SECTIONS: ["switching", "camera"]}
    )
    assert result["step_id"] == "cameras"
    selector = next(v for k, v in result["data_schema"].schema.items() if str(k) == "cameras")
    assert [o["label"] for o in selector.config["options"]][:1] == ["1: Input 1"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"cameras": ["1"], "shading": False}
    )
    await hass.async_block_till_done()
    assert mock_config_entry.options["cameras"] == ["1"]
    assert hass.states.get(entity_id(hass, "number", "camera1_iris")) is not None


async def test_transition_style_select(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Only the styles the switcher has; the old sensor is removed."""
    mock_config_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", DOMAIN, f"{MINI_UID}_me1_transition_style", config_entry=mock_config_entry
    )
    client = await setup(hass, mock_config_entry)
    assert (
        registry.async_get_entity_id("sensor", DOMAIN, f"{MINI_UID}_me1_transition_style") is None
    )
    style = entity_id(hass, "select", "me1_style")
    # The Mini Extreme has a DVE but no stinger.
    assert hass.states.get(style).attributes["options"] == ["mix", "dip", "wipe", "dve"]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": style, "option": "wipe"}, blocking=True
    )
    assert client.sent[-1] == commands.transition_style(0, 2)
    client.push("TrSS", bytes([0, 4, 1, 4, 1]))
    await flush(hass)
    assert hass.states.get(style).state == "unknown"


async def test_audio_controls_fairlight(hass: HomeAssistant) -> None:
    """Fader, pan, gain, delay, EQ, compressor and limiter per Fairlight channel."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM Mini Extreme",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["audio"]},
        unique_id=MINI_UID,
    )
    client = await setup(hass, entry)

    def state(platform: str, key: str) -> str:
        return hass.states.get(entity_id(hass, platform, key)).state

    assert state("number", "audio_1_255_fader") == "-4.8"
    assert state("number", "audio_1_255_gain") == "0.66"
    assert state("number", "audio_1_255_pan") == "-12"
    assert state("number", "audio_2_65280_delay") == "0"
    assert state("switch", "audio_1_256_eq") == STATE_ON
    assert state("switch", "audio_1_256_compressor") == STATE_ON
    assert state("switch", "audio_1_255_limiter") == STATE_OFF
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("number", DOMAIN, f"{MINI_UID}_audio_1_256_delay") is None

    for key, value, expected in (
        ("audio_1_256_fader", -10, commands.fairlight_source(1, -256, fader=-1000)),
        ("audio_1_256_gain", 3.5, commands.fairlight_source(1, -256, gain=350)),
        ("audio_1_256_pan", -40, commands.fairlight_source(1, -256, balance=-4000)),
        ("audio_2_65280_delay", 1, commands.fairlight_source(2, -65280, delay=1)),
    ):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", key), "value": value},
            blocking=True,
        )
        assert client.sent[-1] == expected
    for key, service, expected in (
        ("audio_1_256_eq", "turn_off", commands.fairlight_source(1, -256, eq=False)),
        (
            "audio_1_255_compressor",
            "turn_on",
            commands.fairlight_dynamics(1, -255, "compressor", True),
        ),
        ("audio_1_256_limiter", "turn_off", commands.fairlight_dynamics(1, -256, "limiter", False)),
    ):
        await hass.services.async_call(
            "switch", service, {"entity_id": entity_id(hass, "switch", key)}, blocking=True
        )
        assert client.sent[-1] == expected


async def test_audio_controls_classic(hass: HomeAssistant) -> None:
    """Classic audio: fader in dB and pan."""
    FakeClient.capture = "production_studio_4k"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ATEM 2 M/E",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["audio"]},
        unique_id=MINI_UID,
    )
    client = await setup(hass, entry)
    assert hass.states.get(entity_id(hass, "number", "audio_1_fader")).state == "0.0"
    assert hass.states.get(entity_id(hass, "number", "audio_2_fader")).state == "-6.6"
    assert hass.states.get(entity_id(hass, "number", "audio_1_pan")).state == "13"
    for key, value, expected in (
        ("audio_1_fader", -6, commands.classic_audio(1, gain=16423)),
        ("audio_1_fader", -60, commands.classic_audio(1, gain=0)),
        ("audio_1_pan", 20, commands.classic_audio(1, balance=2000)),
    ):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", key), "value": value},
            blocking=True,
        )
        assert client.sent[-1] == expected
    client.state.classic_audio[1].gain = 0
    client.push("AMIP", bytes([0, 3]) + bytes(14))
    await flush(hass)
    entry.runtime_data._notify_all()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "number", "audio_1_fader")).state == "-60.0"
    client.state.classic_audio[1].gain = None
    entry.runtime_data._notify_all()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "number", "audio_1_fader")).state == "unknown"


async def test_streaming_since(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """The stream's start time; after a reconnect it comes from the switcher's duration."""
    client = await setup(hass, mock_config_entry)
    since = entity_id(hass, "sensor", "stream_started")
    assert hass.states.get(since).state == "unknown"
    client.push("StRS", struct.pack(">HH", 0x0004, 0))
    await flush(hass)
    started = dt_util.parse_datetime(hass.states.get(since).state)
    assert abs((dt_util.utcnow() - started).total_seconds()) < 5
    client.push("StRS", struct.pack(">HH", 0x0001, 0))
    await flush(hass)
    assert hass.states.get(since).state == "unknown"
    # Reconnecting during a stream that has run for an hour.
    client.state.streaming = 0x0004
    client.state.stream_duration = 3600
    entry_hub = mock_config_entry.runtime_data
    entry_hub._reset_watch()
    entry_hub._notify_all()
    await hass.async_block_till_done()
    started = dt_util.parse_datetime(hass.states.get(since).state)
    assert 3590 < (dt_util.utcnow() - started).total_seconds() < 3610

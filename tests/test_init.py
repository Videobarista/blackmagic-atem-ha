"""Tests for setup, entities, reconnecting and the mixer message entity."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import struct
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant.common import (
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
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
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
    style = hass.states.get(entity_id(hass, "select", "me1_style"))
    assert style.state == "mix"
    assert style.attributes["next_transition"] == "Background"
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
    style = hass.states.get(entity_id(hass, "select", "me1_style"))
    assert style.state == "dve"
    assert style.attributes["next_transition"] == "Key 1 + Key 2"


async def test_new_macro_adds_button(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A macro recorded on the switcher gets a button without a reload."""
    client = await setup(hass, mock_config_entry)
    name = b"Opening"
    client.push("MPrp", struct.pack(">HBBHH", 9, 1, 0, len(name), 0) + name)
    await flush(hass)
    assert hass.states.get(entity_id(hass, "button", "macro10")).name.endswith("Macro 010 Opening")
    # A rename on the switcher renames the button right away.
    name = b"Intro"
    client.push("MPrp", struct.pack(">HBBHH", 0, 1, 0, len(name), 0) + name)
    await flush(hass)
    assert hass.states.get(entity_id(hass, "button", "macro1")).name.endswith("Macro 001 Intro")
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
    style = registry.async_get_entity_id("select", DOMAIN, "7c2e0d080c80_me2_style")
    assert hass.states.get(style).attributes["next_transition"] == "Key 1"
    assert registry.async_get_entity_id("sensor", DOMAIN, "7c2e0d080c80_streaming") is None


async def test_diagnostics(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Diagnostics redact the address and include the capabilities."""
    await setup(hass, mock_config_entry)
    data = await async_get_config_entry_diagnostics(hass, mock_config_entry)
    assert data["entry"]["data"]["host"] == "**REDACTED**"
    assert data["capabilities"]["mix_effects"] == 1
    assert data["connected"] is True
    # Neither the address nor the switcher's id appears anywhere.
    assert "192.0.2.10" not in str(data)
    assert MINI_UID not in str(data)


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
    assert left.name.endswith("Audio Input 1 L AFV")
    assert left.state == "afv"
    assert left.attributes["options"] == ["off", "on", "afv"]
    mic = hass.states.get(entity_id(hass, "select", "audio_1301_65280"))
    assert mic.name.endswith("Audio Mic 1 AFV")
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
    assert state("audio_1").name.endswith("Audio Input 1 AFV")
    assert state("audio_2001").name.endswith("Audio Media Player 1 AFV")
    assert state("audio_2001").state == "afv"
    assert state("audio_1001").name.endswith("Audio XLR AFV")
    assert state("audio_1001").attributes["options"] == ["off", "on"]
    assert state("audio_1201").name.endswith("Audio RCA AFV")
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


async def call(hass: HomeAssistant, service: str, entity: str, **data: Any) -> None:
    """Call one of the integration's actions on an entity."""
    await hass.services.async_call(DOMAIN, service, {"entity_id": entity, **data}, blocking=True)


async def test_rates_as_attributes(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Transition and fade to black rates: attributes, set with the set_rates action."""
    client = await setup(hass, mock_config_entry)
    style_id = entity_id(hass, "select", "me1_style")
    ftb_id = entity_id(hass, "switch", "me1_fade_to_black")
    style = hass.states.get(style_id)
    assert (style.attributes["rate"], style.attributes["duration"]) == (25, "1:01")
    assert hass.states.get(ftb_id).attributes["rate"] == 25
    await call(hass, "set_rates", style_id, transition_rate=30, fade_to_black_rate=12)
    assert client.sent[-2:] == [
        commands.transition_rate(0, 0, 30),
        commands.fade_to_black_rate(0, 12),
    ]
    await call(hass, "set_rates", ftb_id, transition_rate=40, fade_to_black_rate=10)
    assert client.sent[-2:] == [
        commands.transition_rate(0, 0, 40),
        commands.fade_to_black_rate(0, 10),
    ]
    client.push("TrSS", bytes([0, 2, 1, 2, 1]))
    client.push("TWpP", bytes([0, 50]) + bytes(18))
    client.push("FtbP", bytes([0, 12, 0, 0]))
    await flush(hass)
    assert hass.states.get(style_id).attributes["duration"] == "2:02"
    assert hass.states.get(ftb_id).attributes["rate"] == 12
    # A stinger has no rate.
    client.push("TrSS", bytes([0, 4, 1, 4, 1]))
    await flush(hass)
    assert hass.states.get(style_id).attributes["rate"] is None
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "set_rates", style_id, transition_rate=30)
    assert error.value.translation_key == "no_transition_rate"
    # Wrong target, nothing to set, an entity of another integration.
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_audio", style_id, fader=0)
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_rates", style_id)
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_rates", "sensor.not_ours", transition_rate=30)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "set_rates", {"device_id": "x", "transition_rate": 30}, blocking=True
        )


def audio_entry(capture: str = "mini_extreme", **options: Any) -> MockConfigEntry:
    """An entry with the audio section."""
    FakeClient.capture = capture
    return MockConfigEntry(
        domain=DOMAIN,
        title="ATEM",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["audio"], **options},
        unique_id=MINI_UID,
    )


async def test_audio_strip_fairlight(hass: HomeAssistant) -> None:
    """One strip per channel: fader as value, the rest as attributes and actions."""
    client = await setup(hass, audio_entry())
    right = entity_id(hass, "number", "audio_1_255_fader")
    state = hass.states.get(right)
    assert state.name == "ATEM Audio Input 1 R"
    assert state.state == "-4.8"
    assert state.attributes["on_air"] is True
    assert state.attributes["pan"] == -12
    assert state.attributes["gain"] == 0.66
    assert state.attributes["eq"] is True
    assert "delay" not in state.attributes
    left = hass.states.get(entity_id(hass, "number", "audio_1_256_fader")).attributes
    assert left["compressor"] is True
    assert left["compressor_threshold"] == -35.0
    assert left["compressor_ratio"] == 2.0
    assert left["compressor_attack"] == 1.4
    assert left["compressor_release"] == 93.0
    assert left["limiter_threshold"] == -12.0
    mic2 = hass.states.get(entity_id(hass, "number", "audio_2_65280_fader")).attributes
    assert mic2["on_air"] is False
    assert "delay" not in mic2
    # Only the strip and the AFV select per channel.
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("switch", DOMAIN, f"{MINI_UID}_audio_1_256_eq") is None

    strip = entity_id(hass, "number", "audio_1_256_fader")
    await hass.services.async_call(
        "number", "set_value", {"entity_id": strip, "value": -10}, blocking=True
    )
    assert client.sent[-1] == commands.fairlight_source(1, -256, fader=-1000)
    await call(hass, "set_audio", strip, pan=-40, gain=3.5, eq=False, eq_gain=-3, makeup_gain=6)
    assert client.sent[-1] == commands.fairlight_source(
        1, -256, balance=-4000, gain=350, eq=False, eq_gain=-300, makeup_gain=600
    )
    assert left["expander"] is False
    await call(hass, "set_expander", strip, enabled=True)
    assert client.sent[-1] == commands.fairlight_expander(1, -256, enabled=True)
    # Delay: only on the microphone inputs, up to their maximum.
    mic = entity_id(hass, "number", "audio_1301_65280_fader")
    attributes = hass.states.get(mic).attributes
    assert (attributes["delay"], attributes["max_delay"]) == (0, 8)
    await call(hass, "set_audio", mic, delay=4)
    assert client.sent[-1] == commands.fairlight_source(1301, -65280, delay=4)
    sent = len(client.sent)
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "set_audio", mic, delay=9)
    assert error.value.translation_key == "delay_too_long"
    assert error.value.translation_placeholders == {"max_delay": "8"}
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "set_audio", strip, delay=1)
    assert error.value.translation_key == "no_delay"
    assert len(client.sent) == sent
    await call(hass, "set_compressor", strip, enabled=True, threshold=-20, ratio=4, attack=5)
    assert client.sent[-1] == commands.fairlight_compressor(
        1, -256, enabled=True, threshold=-2000, ratio=400, attack=500
    )
    await call(hass, "set_limiter", strip, enabled=False, release=50)
    assert client.sent[-1] == commands.fairlight_limiter(1, -256, enabled=False, release=5000)
    # The switcher's audio tally moves "on air".
    client.push("FMTl", struct.pack(">H", 1) + bytes(6) + struct.pack(">qHB", -65280, 2, 1))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "number", "audio_2_65280_fader")).attributes["on_air"]
    # A rename in ATEM Software Control renames the strip and its AFV select.
    afv = entity_id(hass, "select", "audio_1_255")
    assert hass.states.get(afv).name == "ATEM Audio Input 1 R AFV"
    client.push("InPr", struct.pack(">H", 1) + b"Presenter".ljust(20, b"\0") + b"PRES")
    await flush(hass)
    assert hass.states.get(right).name == "ATEM Audio Presenter R"
    assert hass.states.get(afv).name == "ATEM Audio Presenter R AFV"


async def test_audio_strip_classic(hass: HomeAssistant) -> None:
    """Classic audio: fader and pan; no gain, EQ or dynamics."""
    client = await setup(hass, audio_entry("production_studio_4k"))
    strip = entity_id(hass, "number", "audio_1_fader")
    state = hass.states.get(strip)
    assert state.state == "0.0"
    assert state.attributes == {
        **{k: v for k, v in state.attributes.items() if k not in ("on_air", "pan")},
        "on_air": True,
        "pan": 13,
    }
    assert hass.states.get(entity_id(hass, "number", "audio_2_fader")).state == "-6.6"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": strip, "value": -6}, blocking=True
    )
    assert client.sent[-1] == commands.classic_audio(1, gain=16423)
    await call(hass, "set_audio", strip, fader=-60, pan=20)
    assert client.sent[-1] == commands.classic_audio(1, gain=0, balance=2000)
    refusals = (
        ("set_audio", {"gain": 3}, "classic_audio_fader_pan_only"),
        ("set_compressor", {"enabled": True}, "classic_audio_no_dynamics"),
        ("set_limiter", {"enabled": True}, "classic_audio_no_dynamics"),
        ("set_expander", {"enabled": True}, "classic_audio_no_dynamics"),
    )
    for service, data, key in refusals:
        with pytest.raises(ServiceValidationError) as error:
            await call(hass, service, strip, **data)
        assert error.value.translation_key == key


async def test_monitor_only_names_follow_renames(hass: HomeAssistant) -> None:
    """Monitor only: the read-only strip and AFV sensors follow a rename too."""
    client = await setup(hass, audio_entry(monitor_only=True))
    strip = entity_id(hass, "sensor", "audio_1_255_fader")
    afv = entity_id(hass, "sensor", "audio_1_255")
    assert hass.states.get(strip).name == "ATEM Audio Input 1 R"
    assert hass.states.get(afv).name == "ATEM Audio Input 1 R AFV"
    assert hass.states.get(afv).state == "afv"
    client.push("InPr", struct.pack(">H", 1) + b"Presenter".ljust(20, b"\0") + b"PRES")
    await flush(hass)
    assert hass.states.get(strip).name == "ATEM Audio Presenter R"
    assert hass.states.get(afv).name == "ATEM Audio Presenter R AFV"


def camera_entry(cameras: list[str], **options: Any) -> MockConfigEntry:
    """A Mini Extreme entry with the camera section."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="ATEM Mini Extreme",
        data={"host": "192.0.2.10", "port": 9910},
        options={CONF_SECTIONS: ["switching", "camera"], "cameras": cameras, **options},
        unique_id=MINI_UID,
    )


async def test_inputs_on_air(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Sources on air from the switcher's tally, "2, 5" during a mix."""
    client = await setup(hass, mock_config_entry)
    sensor = entity_id(hass, "sensor", "inputs_on_air")
    assert hass.states.get(sensor).state == "1"
    assert hass.states.get(sensor).attributes["preview"] == "1"
    client.push("TlSr", struct.pack(">H", 3) + bytes([0, 2, 1, 0, 5, 3, 0x0B, 0xC2, 1]))
    await flush(hass)
    state = hass.states.get(sensor)
    assert state.state.startswith("2, 5, ")
    assert state.name.endswith("Input on air")
    assert state.attributes["names"][:2] == ["Input 2", "Input 5"]
    assert state.attributes["preview"] == "5"
    client.push("TlSr", struct.pack(">H", 1) + bytes([0, 0, 1]))
    await flush(hass)
    assert hass.states.get(sensor).state == "none"


async def test_monitor_only(hass: HomeAssistant) -> None:
    """Monitor only: everything shown read-only, nothing can be sent."""
    entry = camera_entry(["1"], monitor_only=True)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    # A control of an earlier setup without monitor only.
    registry.async_get_or_create("select", DOMAIN, f"{MINI_UID}_me1_program", config_entry=entry)
    client = await setup(hass, entry)
    assert registry.async_get_entity_id("select", DOMAIN, f"{MINI_UID}_me1_program") is None
    for platform in ("select", "number", "button", "switch"):
        assert not [
            e
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            if e.domain == platform
        ], platform
    program = hass.states.get(entity_id(hass, "sensor", "me1_program"))
    assert program.state == "Input 1"
    style = hass.states.get(entity_id(hass, "sensor", "me1_style"))
    assert style.state == "mix"
    assert style.attributes["rate"] == 25
    camera = hass.states.get(entity_id(hass, "sensor", "camera1"))
    assert camera.state == "on_air"
    ftb = hass.states.get(entity_id(hass, "binary_sensor", "me1_fade_to_black"))
    assert ftb.state == STATE_OFF
    assert ftb.attributes["rate"] == 25
    sent = len(client.sent)
    with pytest.raises(ServiceValidationError):
        await call(hass, "camera_action", entity_id(hass, "sensor", "camera1"), action="auto_iris")
    with pytest.raises(HomeAssistantError):
        await entry.runtime_data.async_send(commands.cut(0))
    assert len(client.sent) == sent
    client.push("PrgI", bytes([0, 0, 0, 2]))
    await flush(hass)
    assert hass.states.get(entity_id(hass, "sensor", "me1_program")).state == "Input 2"


async def test_options_flow_cameras_loaded(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """With the switcher running, cameras are offered with their input names."""
    await setup(hass, mock_config_entry)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SECTIONS: ["switching", "camera"], "monitor_only": False}
    )
    assert result["step_id"] == "cameras"
    selector = next(v for k, v in result["data_schema"].schema.items() if str(k) == "cameras")
    assert [o["label"] for o in selector.config["options"]][:1] == ["1: Input 1"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"cameras": ["1"]}
    )
    await hass.async_block_till_done()
    assert mock_config_entry.options["cameras"] == ["1"]
    assert hass.states.get(entity_id(hass, "sensor", "camera1")) is not None


async def test_actions_need_a_loaded_switcher(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """An action on an entity whose switcher is not loaded is refused."""
    client = await setup(hass, mock_config_entry)
    style = entity_id(hass, "select", "me1_style")
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_rates", style, transition_rate=30)
    assert client


async def test_camera(hass: HomeAssistant) -> None:
    """One sensor per camera: tally as state, iris (f-number) and everything else as attributes."""
    client = await setup(hass, camera_entry(["1", "2"]))
    camera = entity_id(hass, "sensor", "camera1")
    state = hass.states.get(camera)
    assert state.name == "ATEM Mini Extreme Camera 1"
    assert state.state == "on_air"
    attributes = state.attributes
    assert attributes["iris"] == 1.2  # aperture value 1292 in the capture
    assert attributes["white_balance"] == 5150
    assert attributes["shutter"] == 50
    assert attributes["lift_y"] == 0.21
    assert attributes["gain_y"] == 1.0
    assert attributes["saturation"] == 100
    assert attributes["detail"] == "low"
    assert attributes["nd_filter"] == 0
    assert hass.states.get(entity_id(hass, "sensor", "camera2")).state == "off_air"
    # Old number entities of 2.0 are gone.
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("number", DOMAIN, f"{MINI_UID}_camera1_iris") is None

    await call(hass, "set_camera", camera, iris=4, white_balance=4800, tint=10, lift_y=0.5)
    assert client.sent[-3:] == [
        commands.camera_control(1, 0, 2, 0x80, (8192,)),
        commands.camera_control(1, 1, 2, 2, (4800, 10)),
        commands.camera_control(1, 8, 0, 0x80, (0, 0, 0, 1024)),
    ]
    await call(hass, "set_camera", camera, nd_filter=4)
    assert client.sent[-1] == commands.camera_control(1, 1, 16, 0x80, (8192,))
    await call(hass, "set_camera", camera, detail="high")
    assert client.sent[-1] == commands.camera_control(1, 1, 8, 1, (3,))
    # Never a guessed value: a parameter the switcher has not reported is only sent
    # when the caller gives all of it.
    camera2 = entity_id(hass, "sensor", "camera2")
    client.state.cameras[2].pop((8, 6), None)
    client.state.cameras[2].pop((8, 0), None)
    client.state.cameras[2][(1, 2)] = (5600,)  # white balance without tint
    sent = len(client.sent)
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "set_camera", camera2, hue=90)
    assert error.value.translation_key == "camera_values_unknown"
    assert error.value.translation_placeholders == {"values": "saturation"}
    with pytest.raises(ServiceValidationError) as error:
        await call(hass, "set_camera", camera2, lift_r=0.1, white_balance=4800, iris=4)
    assert error.value.translation_placeholders == {"values": "tint, lift_g, lift_b, lift_y"}
    assert len(client.sent) == sent  # nothing at all was sent, not even the iris
    await call(hass, "set_camera", camera2, hue=90, saturation=100)
    assert client.sent[-1] == commands.camera_control(2, 8, 6, 0x80, (1024, 2048))
    await call(hass, "set_camera", camera2, white_balance=4800, tint=0)
    assert client.sent[-1] == commands.camera_control(2, 1, 2, 2, (4800, 0))
    await call(hass, "camera_action", camera, action="auto_focus")
    assert client.sent[-1] == commands.camera_control(1, 0, 1, 0)
    with pytest.raises(ServiceValidationError):
        await call(hass, "set_compressor", camera, enabled=True)
    # Echo and tally update the entity; shading the switcher has not reported is unknown.
    client.push("CCdP", bytes([1, 0, 2, 0x80, 0, 0, 0, 1]) + bytes(8) + b"\x20\x00" + bytes(6))
    client.push("TlSr", struct.pack(">H", 2) + bytes([0, 1, 2, 0, 2, 1]))
    client.state.cameras[1].pop((8, 6), None)
    client.push("CCdP", bytes([1, 1, 8, 1, 0, 1]) + bytes(10) + b"\x07" + bytes(7))
    await flush(hass)
    state = hass.states.get(camera)
    assert state.attributes["iris"] == 4.0
    assert state.state == "preview"
    assert state.attributes["hue"] is None
    assert state.attributes["saturation"] is None
    assert state.attributes["detail"] is None
    attributes2 = hass.states.get(camera2)
    assert attributes2.state == "on_air"
    assert attributes2.attributes["lift_r"] is None  # not reported: unknown, not "neutral"
    assert attributes2.attributes["tint"] is None
    del client.state.cameras[2]
    entry_hub = hass.config_entries.async_entries(DOMAIN)[0].runtime_data
    entry_hub._notify_all()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id(hass, "sensor", "camera2")).attributes["focus"] is None


async def test_camera_names_sort(hass: HomeAssistant) -> None:
    """With ten or more cameras the numbers get a leading zero."""
    await setup(hass, camera_entry(["1", "12"]))
    assert hass.states.get(entity_id(hass, "sensor", "camera1")).name.endswith("Camera 01")
    assert hass.states.get(entity_id(hass, "sensor", "camera12")).name.endswith("Camera 12")


async def test_tile_features_are_served(hass: HomeAssistant) -> None:
    """The bundled tile features are served by Home Assistant and loaded on dashboards."""
    from unittest.mock import AsyncMock, MagicMock

    from custom_components.blackmagic_atem import FRONTEND_URL, async_register_frontend

    # Without the frontend (as in these tests) nothing is registered.
    await async_register_frontend(hass)
    hass.http = MagicMock()
    hass.http.async_register_static_paths = AsyncMock()
    hass.config.components.add("frontend")
    with patch("homeassistant.components.frontend.add_extra_js_url") as add_url:
        await async_register_frontend(hass)
    config = hass.http.async_register_static_paths.call_args.args[0][0]
    assert config.url_path == FRONTEND_URL
    assert config.path.endswith("frontend/atem-features.js")
    assert add_url.call_args.args[1].startswith(f"{FRONTEND_URL}?v=")

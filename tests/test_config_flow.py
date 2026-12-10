"""Tests for the config flow (user, zeroconf, reconfigure, options)."""

from __future__ import annotations

from ipaddress import ip_address
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.blackmagic_atem.atem import AtemRefusedError, AtemServiceInfo
from custom_components.blackmagic_atem.const import (
    CONF_CAMERAS,
    CONF_HOST,
    CONF_MONITOR_ONLY,
    CONF_PORT,
    CONF_SECTIONS,
    DOMAIN,
    SECTION_CAMERA,
    SECTION_SWITCHING,
)
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import HOST, MINI_UID, PORT, PS4K_UID, FakeClient

pytestmark = pytest.mark.usefixtures("mock_setup_entry")

USER_INPUT = {CONF_HOST: HOST, CONF_PORT: PORT}
SECTIONS = {CONF_SECTIONS: [SECTION_SWITCHING]}


def _zeroconf(
    service: str = "_switcher_ctrl._udp.local.",
    properties: dict[str, Any] | None = None,
    host: str = HOST,
) -> ZeroconfServiceInfo:
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        hostname="ATEM-Mini-Extreme.local.",
        name=f"ATEM Mini Extreme.{service}",
        port=9910,
        type=service,
        properties=properties if properties is not None else {"unique id": MINI_UID},
    )


async def test_user_flow(hass: HomeAssistant) -> None:
    """Manual setup: the unique id comes from the switcher (WhoI)."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "sections"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SECTIONS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ATEM Mini Extreme"
    assert result["data"] == USER_INPUT
    assert result["options"] == {**SECTIONS, CONF_MONITOR_ONLY: False}
    assert result["result"].unique_id == MINI_UID
    assert FakeClient.instances[-1].connected is False


async def test_user_flow_unique_id_from_mdns(hass: HomeAssistant) -> None:
    """Older switchers have no WhoI: the id comes from their mDNS record."""
    FakeClient.capture = "production_studio_4k"
    info = AtemServiceInfo(unique_id=PS4K_UID, name="Studio")
    with patch(
        "custom_components.blackmagic_atem.config_flow.async_query_service_info",
        return_value=info,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
        )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SECTIONS)
    assert result["title"] == "ATEM 2 M/E Production Studio 4K"
    assert result["result"].unique_id == PS4K_UID


@pytest.mark.usefixtures("no_mdns")
async def test_user_flow_without_unique_id(hass: HomeAssistant) -> None:
    """No id anywhere: fall back to host and port."""
    FakeClient.capture = "production_studio_4k"
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SECTIONS)
    assert result["result"].unique_id == f"{HOST}:{PORT}"


@pytest.mark.parametrize(
    ("setup", "error"),
    [
        ({"reachable": False}, "cannot_connect"),
        ({"error": AtemRefusedError(3)}, "no_free_slot"),
        ({"error": RuntimeError("boom")}, "unknown"),
    ],
)
async def test_user_flow_errors(hass: HomeAssistant, setup: dict[str, Any], error: str) -> None:
    """Connection problems show an error and the form again; then it recovers."""
    for name, value in setup.items():
        setattr(FakeClient, name, value)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    FakeClient.reachable, FakeClient.error = True, None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["step_id"] == "sections"


async def test_user_flow_invalid_host(hass: HomeAssistant) -> None:
    """A host with spaces is refused before connecting."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data={CONF_HOST: "bad host", CONF_PORT: PORT}
    )
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    assert FakeClient.instances == []


async def test_user_flow_already_configured_updates_host(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Adding a known switcher again under a new address updates the address."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
        data={CONF_HOST: "192.0.2.99", CONF_PORT: PORT},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config_entry.data[CONF_HOST] == "192.0.2.99"


async def test_zeroconf_flow(hass: HomeAssistant) -> None:
    """A discovered ATEM Mini: confirm, choose sections, done."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "sections"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], SECTIONS)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == MINI_UID
    assert result["data"] == USER_INPUT


async def test_zeroconf_confirm_error(hass: HomeAssistant) -> None:
    """The discovered switcher does not answer when confirming."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf()
    )
    FakeClient.reachable = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_zeroconf_blackmagic_service(hass: HomeAssistant) -> None:
    """Older ATEMs announce _blackmagic._tcp with class AtemSwitcher."""
    FakeClient.capture = "production_studio_4k"
    info = _zeroconf(
        "_blackmagic._tcp.local.",
        {"class": "AtemSwitcher", "unique id": PS4K_UID, "name": "Studio 4K"},
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
    )
    assert result["step_id"] == "zeroconf_confirm"
    assert result["description_placeholders"] == {"name": "Studio 4K", "host": HOST}


@pytest.mark.parametrize(
    ("info", "reason"),
    [
        (_zeroconf("_blackmagic._tcp.local.", {"class": "HyperDeck"}), "not_atem"),
        (_zeroconf(properties={}), "no_unique_id"),
    ],
)
async def test_zeroconf_aborts(hass: HomeAssistant, info: ZeroconfServiceInfo, reason: str) -> None:
    """Other Blackmagic devices and records without an id are ignored."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=info
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason


async def test_zeroconf_known_switcher_new_ip(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A known switcher at a new IP address: the entry follows, no duplicate."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf(host="192.0.2.77")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config_entry.data[CONF_HOST] == "192.0.2.77"


@pytest.mark.usefixtures("no_mdns")
@pytest.mark.parametrize("capture", ["production_studio_4k", None])
async def test_zeroconf_new_ip_not_confirmed(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, capture: str | None
) -> None:
    """A faked announcement does not move the entry: the new address must confirm the id."""
    mock_config_entry.add_to_hass(hass)
    if capture is None:
        FakeClient.reachable = False
    else:
        FakeClient.capture = capture
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_ZEROCONF}, data=_zeroconf(host="192.0.2.66")
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unverified_address"
    assert mock_config_entry.data[CONF_HOST] == HOST


@pytest.mark.parametrize(
    "host", ["10.0.0.5", "fe80::1", "atem.local", "atem-4k.studio.lan.", "ATEM1"]
)
def test_valid_hosts(host: str) -> None:
    """Addresses and host names are accepted."""
    from custom_components.blackmagic_atem.config_flow import _valid_host

    assert _valid_host(host)


@pytest.mark.parametrize(
    "host",
    ["bad host", "-atem", "atem-", "a..b", "http://atem", "atem/x", "atem;rm", "x" * 254, ""],
)
def test_invalid_hosts(host: str) -> None:
    """Anything else is refused."""
    from custom_components.blackmagic_atem.config_flow import _valid_host

    assert not _valid_host(host)


async def test_reconfigure(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Change the address of the same switcher."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.20", CONF_PORT: PORT}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_HOST] == "192.0.2.20"
    # Sections untouched unless chosen.
    assert mock_config_entry.options == {CONF_SECTIONS: ["switching"], CONF_MONITOR_ONLY: False}


async def test_reconfigure_sections(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """A section left out when adding the switcher can be added under Reconfigure."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_SECTIONS: ["switching", "media"]}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.options == {
        CONF_SECTIONS: ["switching", "media"],
        CONF_MONITOR_ONLY: False,
    }


async def test_reconfigure_wrong_device(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The new address answers with another switcher's id."""
    mock_config_entry.add_to_hass(hass)
    FakeClient.capture = "production_studio_4k"
    info = AtemServiceInfo(unique_id=PS4K_UID, name=None)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    with patch(
        "custom_components.blackmagic_atem.config_flow.async_query_service_info",
        return_value=info,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_device"
    assert mock_config_entry.data[CONF_HOST] == HOST


async def test_reconfigure_errors(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Invalid host and an unreachable switcher keep the form open."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "bad host", CONF_PORT: PORT, CONF_SECTIONS: ["audio"]}
    )
    assert result["errors"] == {CONF_HOST: "invalid_host"}
    # The form keeps what was entered.
    defaults = {str(key): key.default() for key in result["data_schema"].schema}
    assert defaults[CONF_HOST] == "bad host"
    assert defaults[CONF_SECTIONS] == ["audio"]
    FakeClient.reachable = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_options_flow(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Sections can be changed afterwards."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SECTIONS: []}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {CONF_SECTIONS: [], CONF_MONITOR_ONLY: False}


def _camera_labels(result: dict[str, Any]) -> list[str]:
    selector = next(
        value for key, value in result["data_schema"].schema.items() if str(key) == CONF_CAMERAS
    )
    return [option["label"] for option in selector.config["options"]]


async def test_user_flow_with_cameras(hass: HomeAssistant) -> None:
    """The camera section asks which camera ids to add."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}, data=USER_INPUT
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_SECTIONS: [SECTION_SWITCHING, SECTION_CAMERA]}
    )
    assert result["step_id"] == "cameras"
    assert _camera_labels(result)[:2] == ["1: Input 1", "2: Input 2"]
    assert len(_camera_labels(result)) == 8
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_CAMERAS: []})
    assert result["errors"] == {CONF_CAMERAS: "no_cameras"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CAMERAS: ["3", "1"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        CONF_SECTIONS: [SECTION_SWITCHING, SECTION_CAMERA],
        CONF_MONITOR_ONLY: False,
        CONF_CAMERAS: ["1", "3"],
    }


async def test_reconfigure_cameras(hass: HomeAssistant, mock_config_entry: MockConfigEntry) -> None:
    """Reconfigure can add the camera section and choose cameras."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, CONF_SECTIONS: [SECTION_SWITCHING, SECTION_CAMERA]}
    )
    assert result["step_id"] == "cameras"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_CAMERAS: ["2"]}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.options == {
        CONF_SECTIONS: [SECTION_SWITCHING, SECTION_CAMERA],
        CONF_MONITOR_ONLY: False,
        CONF_CAMERAS: ["2"],
    }


async def test_options_flow_cameras_not_loaded(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Without a running switcher the chosen cameras are still offered."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={CONF_SECTIONS: [SECTION_CAMERA], CONF_CAMERAS: ["4"]}
    )
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SECTIONS: [SECTION_CAMERA]}
    )
    assert result["step_id"] == "cameras"
    assert _camera_labels(result) == ["4"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CAMERAS: []}
    )
    assert result["errors"] == {CONF_CAMERAS: "no_cameras"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_CAMERAS: ["4"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_CAMERAS] == ["4"]

# Blackmagic ATEM Switcher for Home Assistant

Control and monitor Blackmagic Design ATEM video switchers from Home Assistant, over the local network (UDP port 9910). Built on [PyATEMMax](https://github.com/clvLabs/PyATEMMax).

This integration deliberately covers the *routing and status* side of the switcher: switching inputs, AUX routing, transitions, fade to black and health status. Audio mixing, camera color correction and effects are intentionally out of scope — that is what the official ATEM Software Control is for.

> **Status: untested beta.** This integration has been built against the documented PyATEMMax API but has not yet been verified against physical hardware. Issue reports with real switchers are very welcome.

## Features

The integration creates one device per switcher with these entities (ME1 only):

| Entity | Type | Description |
|---|---|---|
| Program | select | Source on the ME1 program bus (hot switch) |
| Preview | select | Source on the ME1 preview bus |
| AUX 1..n | select | Source routed to each AUX output (count auto-detected) |
| Video format | select | Switcher video mode (1080p25, 1080p50, …), filtered to modes the switcher reports as supported. Config category — changing this mid-production is disruptive. |
| Cut | button | Hard cut program/preview |
| Auto | button | Auto transition program/preview |
| Fade to black | switch | FTB on ME1, reflects actual state |
| In transition | binary sensor | ME1 transition in progress |
| Connection | binary sensor | Link to the switcher alive |
| Main power / Backup power | binary sensor | PSU status (backup disabled by default; enable it on dual-PSU models) |
| Model | sensor | Model name, protocol version, input/AUX counts |

Source lists are built dynamically from what the switcher reports: input count, input names (long names from the switcher itself), SuperSource presence and AUX bus count. From an ATEM Mini to a 2 M/E Production Studio, the entities adapt.

## Installation

### HACS (recommended)

1. HACS → Integrations → ⋮ → *Custom repositories*
2. Add this repository URL, category *Integration*
3. Install **Blackmagic ATEM Switcher** and restart Home Assistant

### Manual

Copy `custom_components/blackmagic_atem` into your `config/custom_components/` folder and restart Home Assistant.

## Configuration

Settings → Devices & Services → *Add Integration* → **Blackmagic ATEM Switcher**. Enter the switcher's IP address. The integration connects during setup, so the switcher must be powered on and reachable.

Give the switcher a fixed IP (DHCP reservation or static) — the IP address is the identity of the device.

## Example automation

```yaml
# End of broadcast: fade to black, then route color bars to AUX 1
script:
  end_of_show:
    sequence:
      - service: switch.turn_on
        target:
          entity_id: switch.atem_fade_to_black
      - delay: "00:00:02"
      - service: select.select_option
        target:
          entity_id: select.atem_aux_1
        data:
          option: "Color Bars"
```

## Notes & limitations

- **ME1 only.** Multi-ME models are controlled on their main row.
- **No streaming/recording control.** ATEM Mini Pro streaming/recording uses a newer protocol revision than PyATEMMax implements. See the roadmap below.
- **Firmware compatibility.** PyATEMMax implements the protocol as documented up to ATEM firmware 7.5. Basic switching is known to work on newer firmware in the community, but this is not guaranteed by the library.
- **Plays nice with others.** The ATEM accepts multiple simultaneous clients; this integration is one lightweight extra client next to ATEM Software Control or hardware panels. It listens to push updates rather than polling, keeping network chatter minimal — relevant, since ATEMs are known to get grumpy on noisy networks.
- **Security.** The ATEM protocol has no authentication. Keep the switcher in a closed/VLAN'd production network; this integration does nothing to change that threat model.
- **Licensing.** This integration is licensed under GPLv3, in line with its PyATEMMax dependency (GPL, a derivative of the SKAARHOJ Arduino library).

## Roadmap

- Streaming/recording control for Mini Pro/Extreme models (requires a newer protocol implementation)
- Tally sensors per input
- Macro execution

## Credits

- [PyATEMMax](https://github.com/clvLabs/PyATEMMax) by Tony Aguilar (clvLabs), a port of the [SKAARHOJ ATEMmax](https://github.com/kasperskaarhoj/SKAARHOJ-Open-Engineering) Arduino library.
- Blackmagic Design for the ATEM SDK documentation.

*Not affiliated with or endorsed by Blackmagic Design.*

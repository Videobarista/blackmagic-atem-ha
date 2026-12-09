# Blackmagic ATEM for Home Assistant

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Ruff workflow](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/codeql.yml)
[![Local only](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fblackmagic-atem-ha%2Fmain%2Fcustom_components%2Fblackmagic_atem%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![Quality scale: Bronze](https://img.shields.io/badge/quality%20scale-aligned%20with%20Bronze-cd7f32.svg)](#quality-scale)
[![Tests](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/tests.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Videobarista/blackmagic-atem-ha/badge)](https://scorecard.dev/viewer/?uri=github.com/Videobarista/blackmagic-atem-ha)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Videobarista/blackmagic-atem-ha?sort=semver)](https://github.com/Videobarista/blackmagic-atem-ha/releases)

**Run your ATEM from Home Assistant.** Switch program and preview, fire
macros, go on air, start a recording, ride faders and shade cameras — from a
dashboard, a phone, a wall tablet or an automation. The switcher pushes every
change instantly, so Home Assistant always shows what the switcher really does,
also when someone works on the panel or in ATEM Software Control.

- 🎛️ **Switching, media, audio and camera control** in one device per switcher
- ⚡ **Instant**: push updates, no polling, a 25 fps transition gives a handful of state changes, not hundreds
- 🔍 **Finds your switchers** on the network; works with every model from what the switcher reports about itself
- 🧩 **Only what you need**: sections and cameras are opt-in, so a big switcher does not flood Home Assistant
- 💬 **Tells you why**: the switcher's remarks ("DVE unavailable", "Cannot record: disk not formatted") in one sensor and event, not in your log
- 🔒 **Local only**: its own implementation of the ATEM protocol, no cloud, no SDK, no extra Python packages

## What you get

| Section | Entities |
|---|---|
| **Always** | connection, model, IP address, video mode, power supplies, mixer message; on streaming/recording models: on air and record switches with status, stream bitrate, cache and *streaming since*, recording time left |
| **Switching** <sub>(on by default)</sub> | program/preview per M/E, cut, auto, fade to black, transition style and rates, upstream and downstream keyers, aux outputs, multiview windows, macros |
| **Media** <sub>(opt-in)</sub> | still or clip per media player |
| **Audio** <sub>(opt-in)</sub> | on/off/AFV, fader and pan per channel; Fairlight also input gain, delay, EQ, compressor and limiter |
| **Camera** <sub>(opt-in, per camera)</sub> | iris, focus, zoom, gain, white balance, tint, shutter, detail, auto focus/iris/white balance; optional shading (lift, gamma, gain, offset, contrast, hue, saturation) |

Entity names start with their section (*Switching ME1 Program*, *Audio Mic 1 Fader*,
*Camera 1 Iris*), so each section stays together on the device page.

<details>
<summary><b>All entities in detail</b></summary>

<sub>

**Always**
- **Connection** (binary sensor): off when the switcher is unreachable. **Model**, **Video mode**, **IP address** (with port and unique id; the unique id is also the device's serial number) and **Power supply** (one per input; two on dual-supply models).
- **Mixer message** (sensor): see [Mixer messages](#mixer-messages). Shows *Ready* after start-up and after reconnecting.
- **On air (streaming)** (switch) with the stream settings stored in the switcher; **Streaming** (idle, connecting, streaming, stopping); **Stream bitrate** (Mbit/s) and **Stream cache used** (%) while streaming; **Streaming since** (timestamp, shown as the running duration).
- **Record** (switch); **Recording** (idle, recording, stopping, with disk status and disks as attributes); **Recording time left** (minutes).

**Switching**
- **ME*n* Program** / **Preview** (selects): only the sources this M/E accepts.
- **AUX *nn*** (selects): one per output, each listing only the sources allowed there.
- **ME*n* Cut** / **Auto** (buttons), **Fade to black** (switch), **Key *k*** and **DSK *k*** (switches).
- **ME*n* Transition style** (select): mix, dip, wipe, and DVE/stinger on models that have them. **Transition rate** and **Fade to black rate** (numbers, frames, with the duration as `seconds:frames`).
- **ME*n* In transition** (binary sensor), **Next transition** (sensor).
- **Macro *nnn* *name*** (buttons, following renames; new macros appear without a restart), **Stop macro**, **Macro running**.
- **Multiview *m* Window *nn*** (selects, disabled by default).

**Media**: **Media player *n*** (select): the still or clip it holds.

**Audio**
- **Audio *input*** (select): off, on or AFV; inputs that cannot follow video only offer off and on. Dual mono gets L and R.
- **Fader** (dB) and **Pan** (−100 % left … +100 % right).
- Fairlight only: **Gain** (dB), **Delay** (frames, on inputs that have one), **EQ**, **Compressor** and **Limiter** (switches). Audio meters are not available.

**Camera** — the switcher passes camera control to Blackmagic cameras over the SDI return (HDMI on ATEM Mini models); camera *n* is the camera on input *n*. That link is one-way, so you choose the cameras yourself. The switcher echoes every value, so the entities follow panels and ATEM Software Control too; a value nobody set since start-up shows as unknown.
- **Iris**, **Focus**, **Zoom** (%), **Gain** (dB), **White balance** (K), **Tint**, **Shutter speed (1/x)**, **Detail** (select), **Auto focus**, **Auto iris**, **Auto white balance** (buttons).
- With **shading**: **Lift**, **Gamma**, **Gain**, **Offset** for Y, R, G, B (R/G/B disabled by default), **Contrast**, **Hue**, **Saturation**, **Contrast pivot** and **Luma mix** (disabled by default), **Reset shading**.

</sub>
</details>

## Tested on

| Switcher | Protocol | |
|---|---|---|
| ATEM Mini Extreme | 2.32 (firmware 10.3) | 1 M/E, Fairlight audio |
| ATEM 2 M/E Production Studio 4K | 2.30 | 2 M/E, classic audio, dual power supply |

<sub>Other ATEMs with protocol 2.28 or newer should work, since everything is built from what the switcher reports. Older models are untested (their dropdowns fall back to a list by source type). Camera control was tested without cameras connected (the switchers accept and echo every value); the stream bitrate and recording to a disk were not tested on hardware yet.</sub>

## Installation

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=blackmagic-atem-ha&category=integration)

1. Click the button, or in HACS: three dots → *Custom repositories* → this repository's URL, category **Integration**.
2. Install **Blackmagic ATEM** and restart Home Assistant.
3. Your switcher shows up under Settings → Devices & Services as discovered, or add it by hand with its IP address.
4. Choose the **sections** (and, with Camera, the cameras and shading). Change them any time under *Configure* or *Reconfigure*.

<sub>Requires Home Assistant 2025.8 or newer, the switcher reachable on UDP port 9910, and one free client slot on the switcher (ATEMs accept a limited number of connections from panels, ATEM Software Control and this integration). Manual install: copy `custom_components/blackmagic_atem` to `config/custom_components/` and restart.</sub>

## Keeping the database small

A big switcher with every section and camera can have hundreds of entities. The
recorder only stores a change, so controls nobody touches cost almost nothing,
and disabled entities are not stored at all. To keep a whole section out of
the history, exclude it in `configuration.yaml` (the section is part of every
entity id; replace `studio_atem` with the name of your switcher):

```yaml
recorder:
  exclude:
    entity_globs:
      - "*.studio_atem_camera_*"
      - "*.studio_atem_audio_*"
```

## Mixer messages

A switcher sometimes refuses something and says why, for example *"DVE
unavailable"*. That is normal switcher behaviour, so it does not go to the
Home Assistant log but to the **Mixer message** sensor (with `received` and
`count`) and the `blackmagic_atem_mixer_message` event (`entry_id`, `host`,
`message`).

The switcher stays silent about most streaming and recording problems, so the
integration adds its own remarks, also when started from a panel: *Cannot
record: disk not formatted*, *Recording stopped: disk full*, *Streaming is still
connecting after 10 s: check the stream settings and the network*, *Streaming
connection lost* and *Streaming connected*.

<details>
<summary>Automation example</summary>

```yaml
automation:
  - alias: "ATEM remark as notification"
    triggers:
      - trigger: event
        event_type: blackmagic_atem_mixer_message
    actions:
      - action: persistent_notification.create
        data:
          title: "ATEM"
          message: "{{ trigger.event.data.message }}"
```
</details>

<details>
<summary><b>Dashboard example</b></summary>

```yaml
type: vertical-stack
cards:
  - type: entities
    entities:
      - select.atem_mini_extreme_switching_me1_program
      - select.atem_mini_extreme_switching_me1_preview
      - select.atem_mini_extreme_switching_me1_transition_style
      - switch.atem_mini_extreme_switching_me1_fade_to_black
  - type: horizontal-stack
    cards:
      - type: button
        entity: button.atem_mini_extreme_switching_me1_cut
      - type: button
        entity: button.atem_mini_extreme_switching_me1_auto
  - type: tile
    entity: sensor.atem_mini_extreme_mixer_message
```
</details>

<details>
<summary><b>How it works</b></summary>

<sub>

- **Push, not polling.** The switcher sends its full state on connect and every change afterwards; changes are bundled for 50 ms and an entity is only written when what it shows changed. Per-frame timecode is ignored.
- **Switched off is normal.** Entities become unavailable and the integration reconnects in the background (2 s up to 60 s). Also when the switcher is off while Home Assistant starts: the entities come from the capabilities stored at the last connection.
- **Leaving cleanly.** The protocol has no goodbye; the switcher frees the slot about 5 s after the last acknowledgement.
- **Layout changes.** Renamed sources and new macros are picked up live; a different layout (more M/Es, keyers, outputs) reloads the entry by itself.
- **New address.** Discovery follows a switcher to a new IP address, after the new address confirms the switcher's unique id.
- **Removal.** Delete the entry under Devices & Services, then remove the integration in HACS. The small capabilities file in `.storage` goes with the entry.

</sub>
</details>

<details>
<summary><b>Security</b></summary>

<sub>

The ATEM protocol has **no password and no encryption**: anyone on the same network can control the switcher, including starting a live stream. Only the network can protect that: put AV equipment in its own VLAN, allow UDP 9910 only from Home Assistant and your ATEM Software Control computers, keep switchers unreachable from the internet and use fixed DHCP reservations.

What the integration adds on top:
- **Outbound only**: one UDP socket per switcher, connected to its address; no listening ports, no stored credentials, no external Python packages.
- **Untrusted device data**: every packet is length-checked, indexes are checked against the reported layout, counts and texts are capped and cleaned, buffers are bounded. A broken or fake switcher cannot make it grow without limit or crash Home Assistant.
- **Validated input and commands**: the host must be an IP address or a valid host name; every value is range-checked before it is sent.
- **Verified announcements**: a faked mDNS announcement cannot redirect Home Assistant to another device.
- **Stream key stays in the switcher**: it is never decoded, stored or shown.
- **Quiet logs**: unexpected errors are logged once per session; diagnostics redact the address and unique id (on older models the MAC address).
- **Signed releases**: every release gets a zip with signed SLSA provenance, built by GitHub Actions. Ruff with the Bandit rules, CodeQL and OpenSSF Scorecard run on every change.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

</sub>
</details>

<details>
<summary><b>Local only and quality scale</b></summary>

<sub>

The integration only talks to your switcher. `scripts/check_local_only.py` (the **Local only** badge) checks the manifest and code: local IoT class, no cloud, no extra packages, no listeners or HTTP clients, only UDP sockets to one remote address, no hard-coded addresses. The tests also record every socket opened and check that each goes to the address you entered.

Aligned with the Home Assistant quality scale **Bronze** (a self-assessment; Home Assistant only grades core integrations), see [`quality_scale.yaml`](custom_components/blackmagic_atem/quality_scale.yaml). One deliberate deviation: setup does not fail while a switcher is switched off, because in a studio that is normal.

</sub>
</details>

## License

[MIT](LICENSE) © 2026 Videobarista.

<sub>Blackmagic Design, ATEM and Fairlight are trademarks of Blackmagic Design Pty Ltd. This is an independent community integration, not affiliated with or endorsed by Blackmagic Design. The protocol implementation is our own; the Blackmagic Switchers SDK was only used as a reference for the feature model, and none of its code is included.</sub>

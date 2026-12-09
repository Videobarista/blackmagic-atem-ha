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

[![Open your Home Assistant instance and open this repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=blackmagic-atem-ha&category=integration)

Control Blackmagic Design ATEM live production switchers from Home Assistant:
program and preview, cut and auto, fade to black, upstream and downstream
keyers, aux outputs, multiview windows and macros, with the switcher's own
state pushed to Home Assistant the moment it changes.

The integration speaks the ATEM control protocol (UDP port 9910) with its own
implementation, written for this project. No ATEM Software Control, no SDK,
no extra Python packages, no cloud.

## Status

Version 1.0 covers **Switching** (with transition style and rates), **Media**
(media player contents), **Audio** (on/off/AFV, fader, pan, and for Fairlight
input gain, delay, EQ, compressor and limiter), **Camera** control (per chosen
camera, shading optional) and **on air/record** with their status, the stream
bitrate and the stream start time.

Tested on real hardware:

| Switcher | Protocol | Notes |
|---|---|---|
| ATEM Mini Extreme | 2.32 (firmware 10.3) | 1 M/E, Fairlight audio, aux outputs with their own source lists |
| ATEM 2 M/E Production Studio 4K | 2.30 | 2 M/E, classic audio, two power supply inputs |

Other ATEMs that speak protocol 2.28 or newer should work, since the
integration builds its entities from what the switcher reports about itself
(number of M/Es, keyers, aux outputs, sources and which source is allowed
where). Older models (protocol below 2.28) are **untested**: they do not
report per-output source lists, so the dropdowns then fall back to a list based on the type of each source.

Camera control was tested on both switchers without cameras connected: the
switchers accept and echo every value. The effect on a real camera, the stream
bitrate and cache values, and recording to a disk have not been tested on
hardware yet.

## Features

All entities are created from what your switcher reports, so a 1 M/E Mini and
a 4 M/E Constellation each get exactly their own set. Everything belongs to one
device per switcher. The names of section entities start with the section
(*Switching ME1 Program*, *Media Player 1*, *Audio Input 1*, *Camera 1 Iris*), so
the device page, which sorts by name, lists each section's entities together.

**Always**
- **Connection** (binary sensor): stays available, off when the switcher is unreachable.
- **Model** (sensor): product name, plus protocol version and audio mixer type as attributes.
- **Power supply** (binary sensor): one per power input; two on models with dual supplies.
- **Video mode** (sensor), for example `1080p25`.
- **Mixer message** (sensor): the switcher's own remarks, see [Mixer messages](#mixer-messages). Shows *Ready* after start-up and after reconnecting.
- **IP address** (sensor): the address in use, with the port and the switcher's unique id as attributes. The unique id is also shown as the device's serial number.
- On models that stream or record:
  - **On air (streaming)** (switch) starts and stops streaming with the stream settings stored in the switcher (set them up in ATEM Software Control); **Streaming** (sensor): idle, connecting, streaming or stopping.
  - **Stream bitrate** (sensor, Mbit/s) and **Stream cache used** (sensor, %) while streaming; zero otherwise.
  - **Streaming since** (sensor, timestamp): when the current stream went on air. Dashboards show it as the running duration ("12 minutes ago"); unknown while not streaming.
  - **Record** (switch) starts and stops recording; **Recording** (sensor): idle, recording or stopping, with the disk situation (`disk_status`: none, no_media, media_full, media_unformatted, ...) and the connected disks as attributes; **Recording time left** (sensor, minutes).

**Switching section**
- **ME*n* Program** and **ME*n* Preview** (selects): the dropdown lists the sources this M/E accepts.
- **AUX *nn*** (selects, zero-padded so they sort): one entity per output, so one source can feed many outputs. Each dropdown only lists the sources the switcher allows on that output (on the ATEM Mini Extreme, for example, the *Direct* inputs are only allowed on their own aux output).
- **ME*n* Cut** and **ME*n* Auto** (buttons). Both follow the M/E's *next transition* selection, see the sensor below.
- **ME*n* Fade to black** (switch).
- **ME*n* Key *k*** (switches): upstream keyers on air.
- **DSK *k*** (switches): downstream keyers on air.
- **ME*n* Transition style** (select): mix, dip, wipe, and DVE and stinger on models that have them. Cut and Auto use the selected style.
- **ME*n* In transition** (binary sensor) and **ME*n* Next transition** (sensor).
- **ME*n* Transition rate** (number, frames): the rate of the selected transition style (mix, dip, wipe or DVE), with the duration as `seconds:frames` and the style as attributes. Unavailable while a stinger is selected, since that runs its clip. **ME*n* Fade to black rate** (number, frames).
- **Macro *nnn* *name*** (buttons): one per recorded macro, named after it and following renames; new macros appear without a restart. **Stop macro** (button) and **Macro running** (sensor).
- **Multiview *m* Window *nn*** (selects): disabled by default, since there are many. Enable the ones you need. Some models keep their preview and program windows fixed; the switcher then ignores a change.

**Audio section** (off by default)
- **Audio *input*** (selects): off, on or AFV (audio follow video) per audio input, for the classic audio mixer and for Fairlight. Inputs that cannot follow video (microphone, XLR, RCA) only offer off and on. A Fairlight input split into dual mono gets one entity per side (L and R).
- **Audio *input* Fader** (number, dB) and **Audio *input* Pan** (number, -100 % left to +100 % right), for classic and Fairlight.
- Fairlight only: **Audio *input* Gain** (input gain, dB), **Audio *input* Delay** (frames, only on inputs that have a delay), and **Audio *input* EQ**, **Compressor** and **Limiter** (switches, on/off). The classic audio mixer has no EQ or dynamics.
- Audio levels (meters) are not available: the switcher only sends them on request at a high rate, which does not fit Home Assistant.

**Media section** (off by default)
- **Media player *n*** (selects): which still or clip from the media pool the media player holds.

**Camera section** (off by default)

The switcher passes camera control to Blackmagic cameras over the SDI return
(HDMI on ATEM Mini models). Camera *n* is the camera on input *n*. That link
only goes one way, so the switcher cannot tell which cameras are connected:
when you turn on the camera section, you choose the cameras yourself. The
switcher remembers the last value it sent per camera and echoes every change,
so the entities also follow ATEM Software Control and hardware panels. A value
nobody has set since the switcher started shows as unknown until it is set.

Per camera (named *Camera n ...*, or *Camera 0n ...* with ten or more cameras so they sort):
- **Iris**, **Focus** and **Zoom** (numbers, %). Zoom needs a lens that supports a zoom position.
- **Gain** (number, dB), **White balance** (number, K), **Tint** (number), **Shutter speed (1/x)** (number, for example 50 for 1/50 s).
- **Detail** (select): off, low, medium or high.
- **Auto focus**, **Auto iris** and **Auto white balance** (buttons).

With **shading** turned on as well (a separate choice):
- **Lift**, **Gamma**, **Gain** and **Offset** for **Y** (luma) and **R**, **G**, **B** (numbers). The red, green and blue ones start disabled; enable the ones you need.
- **Contrast** (%), **Hue** (°) and **Saturation** (%), plus **Contrast pivot** and **Luma mix** (disabled by default).
- **Reset shading** (button).

## Requirements
- An ATEM switcher with a network connection, reachable from Home Assistant on UDP port 9910.
- Home Assistant 2025.8 or newer.
- A free client slot on the switcher. ATEMs accept a limited number of simultaneous connections (panels, ATEM Software Control, this integration); each Home Assistant switcher entry uses one.

## Installation (HACS)
Click the **Open in HACS** button above, or add it by hand:

1. HACS → three dots top right → *Custom repositories*.
2. Add this repository's URL, category **Integration**.
3. Install *Blackmagic ATEM* and restart Home Assistant.

Manual install also works: copy `custom_components/blackmagic_atem` to your `config/custom_components/` folder and restart.

## Setup
- **Discovered**: switchers on the same network show up under Settings → Devices & Services as discovered. Newer models announce themselves as `_switcher_ctrl._udp`, older ones as `_blackmagic._tcp` with `class=AtemSwitcher`. Other Blackmagic gear on the network (HyperDecks, SmartScopes, cameras) is ignored.
- **By hand**: Settings → Devices & Services → *Add integration* → **Blackmagic ATEM**, then enter the IP address.
- Choose the **sections** that get entities: Switching is on by default, Media, Audio and Camera are off, so a big switcher does not flood Home Assistant with entities you do not use. With Camera, the next step asks which cameras to add and whether to add shading. You can change all of this later under *Configure* or *Reconfigure* (which also changes the address).
- The switcher's **unique id** (from its mDNS record, or from the switcher itself on newer firmware) identifies it. When it gets a new IP address, discovery updates the existing entry instead of adding a second device. To change the address yourself, use *Reconfigure* on the entry.

## Removal
1. Settings → Devices & Services → **Blackmagic ATEM** → three dots next to the switcher → *Delete*.
2. In HACS, open *Blackmagic ATEM* → three dots → *Remove*, then restart Home Assistant.

Besides its config entries, the integration stores one small file per switcher (the capabilities seen at the last connection, in `.storage/blackmagic_atem.<entry id>`). Home Assistant removes it together with the entry.

## Mixer messages
While you work, a switcher sometimes refuses something and says why, for example
*"DVE unavailable"* when a keyer needs the DVE that another keyer already uses.
That is normal switcher behaviour, not an error of the integration, so these
messages do not go to the Home Assistant log. They go to:

- the **Mixer message** sensor (last message, with `received` time and a `count` attribute), handy on a dashboard;
- the `blackmagic_atem_mixer_message` event, with `entry_id`, `host` and `message`, for automations.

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

Many refusals are silent on the switcher's side: a source that is not allowed
on an output, or a macro slot that is empty, is simply ignored. The
integration therefore only offers allowed sources in its dropdowns.

The switcher stays silent about most streaming and recording problems, so the
integration adds its own remarks to the same entity, also when the stream or
recording was started from a panel or ATEM Software Control:

- *Cannot record: disk not formatted* (or no disk, disk full): no command is sent
  without a usable disk.
- *Recording: disk too slow (dropping frames)*, *Recording stopped: disk full*.
- *Streaming is still connecting after 10 s: check the stream settings and the
  network* (without a working stream the switcher keeps trying forever),
  *Streaming connection lost; the switcher keeps reconnecting*, *Streaming
  connected* once it recovers, and *Streaming error: ...*.
- *Recording did not start* or *Streaming did not start* when nothing happens.

Real technical problems are logged: a lost or refused connection (all client
slots taken) once per outage instead of on every retry, and unexpected errors
with their details.

## Dashboard examples

### A small switcher panel
```yaml
type: vertical-stack
cards:
  - type: entities
    entities:
      - select.atem_mini_extreme_switching_me1_program
      - select.atem_mini_extreme_switching_me1_preview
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

### Aux outputs as a matrix
```yaml
type: entities
title: Outputs
entities:
  - select.atem_mini_extreme_switching_aux_01
  - select.atem_mini_extreme_switching_aux_02
  - select.atem_mini_extreme_switching_aux_03
```

## How it works
- **Push, not polling.** The switcher sends its complete state on connect and afterwards every change. The integration acknowledges each packet and never polls.
- **Bundled updates.** A transition produces an update for every frame (about 25 per second). The integration collects changes for 50 ms and only writes an entity when something it shows has changed, so an Auto transition gives a handful of state changes, not hundreds.
- **Timecode is ignored.** Some models (the ATEM Mini Extreme among them) send their timecode on every frame. The integration drops it instead of writing it to Home Assistant.
- **Switched off is normal.** When the switcher is unreachable, its entities show as unavailable (the connection sensor shows off) and the integration reconnects in the background with an increasing delay (2 s up to 60 s). This also applies when the switcher is already off while Home Assistant starts: setup does not fail, the entities come from the capabilities stored at the last connection. Going offline and coming back are each logged once at info level.
- **Leaving cleanly.** The ATEM protocol has no goodbye message; a switcher frees the client slot about 5 seconds after the last acknowledgement. On a Home Assistant restart the slot is therefore free again within seconds.
- **Layout changes.** Renamed sources and new or deleted macros are picked up live. If the switcher reports a different layout (another number of M/Es, keyers or outputs), the entry reloads by itself.

## Security
The ATEM control protocol has no password and no encryption: anyone on the same network can control the switcher, with or without this integration. The integration adds its own safeguards on top:

- **Outbound only**: one UDP socket per switcher, connected to the configured address, so the operating system drops datagrams from anyone else. When a switcher is added by hand, one question is sent to the same address on its mDNS port to read its unique id. The integration listens on no ports, stores no credentials and has no external Python dependencies.
- **Untrusted device data**: every packet and command is length-checked; malformed packets are counted and dropped; indexes are checked against the layout the switcher reported; the number of sources, macros, outputs and windows is capped; texts are cleaned of control characters and length-limited; the buffer for out-of-order packets and the queue of unacknowledged commands are bounded. A broken or fake switcher cannot make the integration grow without limit or crash Home Assistant.
- **Validated commands**: every value sent to the switcher is range-checked before it is encoded.
- **Stream key stays in the switcher**: the integration starts and stops streaming but never decodes, stores or shows the stream service settings or key.
- **Checked input**: the host must be an IP address or a valid host name; ports, numbers and options are range-checked by Home Assistant and again before encoding.
- **Announcements are verified**: when an mDNS announcement says a known switcher moved to a new address, the integration first connects to that address and only follows it when the switcher there reports the same unique id. A faked announcement cannot redirect Home Assistant to another device.
- **No log floods**: an unexpected error while handling switcher data is logged once per session with its traceback, then only at debug level.
- **Diagnostics** redact the address and unique id (on older models the unique id is the network card's MAC address).
- **Signed release assets**: every release gets a zip of the integration with a signed SLSA provenance file, built by a GitHub workflow from the tagged code.

What the integration cannot do: the ATEM protocol itself has **no password and no encryption**. Anyone on the same network can control the switcher, including starting a live stream. Put AV equipment in its own network segment (VLAN), allow UDP 9910 only from Home Assistant and your ATEM Software Control computers, keep the switcher unreachable from the internet (no port forwarding), and use fixed DHCP reservations.

The real protection is the network. Put switchers, panels and the computers that run ATEM Software Control in their own VLAN, allow only those and Home Assistant to reach UDP 9910, and block connections from the switchers to other networks and the internet.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Local only
The integration only talks to your switcher, never to the internet or any other service. Two automated checks back the **Local only** badge:

- `scripts/check_local_only.py` (the badge's workflow, standard library only) reads the manifest and the code: local IoT class, no cloud or webhook, no extra Python packages, no listeners, servers or HTTP clients, only UDP sockets connected to one remote address and only from the protocol client, and no hard-coded internet addresses. Every address comes from your configuration or from discovery.
- The tests run the real protocol client against a simulated switcher and record every socket opened during the config flow, setup and commands, and check that all of them go to the address you entered.

The **IoT class** badge shows the class declared in the manifest (`local_push`: the switcher pushes changes over the local network).

This covers the integration itself; what Home Assistant does (for example its optional analytics) is up to your Home Assistant settings.

## Quality scale
This integration is aligned with the Home Assistant quality scale: **Bronze**. Home Assistant only grades core integrations, so this is a self-assessment, not an official tier. See [`quality_scale.yaml`](custom_components/blackmagic_atem/quality_scale.yaml) for the rule-by-rule status.

One deliberate deviation: the `test-before-setup` rule would make setup fail while a switcher is switched off. In a studio a switched-off switcher is normal, so this integration sets up anyway from the stored capabilities and reconnects in the background (the connection is still verified when you first add the switcher).

## License
Released under the [MIT License](LICENSE). Copyright (c) 2026 Videobarista.

Blackmagic Design, ATEM and Fairlight are trademarks of Blackmagic Design Pty
Ltd. This project is an independent community integration and is not
affiliated with or endorsed by Blackmagic Design. The protocol implementation
is our own; the Blackmagic Switchers SDK was only used as a reference for the
feature model, and none of its code is included.

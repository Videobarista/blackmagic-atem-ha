# Blackmagic ATEM for Home Assistant

⭐ **Using or liking this integration? Give it a star on [GitHub](https://github.com/Videobarista/blackmagic-atem-ha)**, it helps other ATEM users find it.

[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Ruff workflow](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/ruff.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/ruff.yml)
[![Hassfest](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hassfest.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hassfest.yml)
[![HACS](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hacs.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/hacs.yml)
[![CodeQL](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/codeql.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/codeql.yml)
[![Local only](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/local-only.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/local-only.yml)
[![IoT class](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FVideobarista%2Fblackmagic-atem-ha%2Fmain%2Fcustom_components%2Fblackmagic_atem%2Fmanifest.json&query=%24.iot_class&label=IoT%20class&color=41BDF5)](#local-only)
[![Quality scale: Gold (aligned)](https://img.shields.io/badge/quality%20scale-Gold%20%28aligned%29-d4af37.svg)](#quality-scale)
[![Tests](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/Videobarista/blackmagic-atem-ha/actions/workflows/tests.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Videobarista/blackmagic-atem-ha/badge)](https://scorecard.dev/viewer/?uri=github.com/Videobarista/blackmagic-atem-ha)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Videobarista/blackmagic-atem-ha?sort=semver)](https://github.com/Videobarista/blackmagic-atem-ha/releases)

## Installation

<!-- ha-marketplace:exclude-start -->
[![Open in the Home Assistant Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Videobarista&repository=blackmagic-atem-ha&category=integration)

1. Click the button, or go to Settings → **Marketplace** and search for **Blackmagic ATEM** (before Home Assistant 2026.11: search for it in HACS).
2. Install it and restart Home Assistant.
3. Your switcher shows up under Settings → Devices & Services as discovered, or add it by hand with its IP address.
4. Choose the **sections**, and whether to use **monitor only**; with Camera, choose the cameras. Change it any time under *Configure* or *Reconfigure*.

Manual install: copy `custom_components/blackmagic_atem` to `config/custom_components/` and restart.
<!-- ha-marketplace:exclude-end -->

<sub>Requires Home Assistant 2025.8 or newer, the switcher reachable on UDP port 9910, and one free client slot on the switcher (ATEMs accept a limited number of connections from panels, ATEM Software Control and this integration).</sub>

## Configuration

**When adding the switcher**

| Setting | What to enter |
|---|---|
| **Host** | The switcher's IP address (or host name). Filled in for you when the switcher was discovered. Give it a fixed address (DHCP reservation) so it stays the same. |
| **Port** | `9910`, the ATEM's control port. Only change it when something in between forwards another port. |

The switcher is checked before the entry is created: if it does not answer,
you get a message and nothing is added. The ATEM has no password, so there is
nothing else to fill in.

**Options** (when adding, and later under *Configure*; host and port under *Reconfigure*)

| Option | Default | What it does |
|---|---|---|
| **Sections** | Switching | Which parts become entities: *Switching*, *Media*, *Audio*, *Camera*. A big switcher gets many entities, so take only what you use. The *Always* entities come regardless. |
| **Monitor only** | off | Show everything read-only; Home Assistant never controls the switcher. See [Monitor only](#monitor-only). |
| **Cameras** | none | With the Camera section: which inputs have a Blackmagic camera connected (the switcher cannot tell). |

Changing an option reloads the entry; entities of a section you switch off are removed.

## What it does

**Run your ATEM from Home Assistant.** Switch program and preview, fire
macros, go on air, start a recording, ride faders, set a compressor and shade
cameras — from a dashboard, a phone, a wall tablet or an automation. The
switcher pushes every change instantly, so Home Assistant always shows what the
switcher really does, also when someone works on the panel or in ATEM Software
Control.

- 🎛️ **Built like a technician thinks**: one entity per audio strip, one per camera, with everything else of it in attributes and actions — a big switcher stays tidy
- 🔴 **Tally**: see which inputs are on air and on preview, per camera and per audio strip too
- 👀 **Monitor only**, if you want: see everything the switcher does, without Home Assistant ever controlling it
- ⚡ **Instant**: push updates, no polling; a 25 fps transition gives a handful of state changes, not hundreds
- 🔍 **Finds your switchers** on the network and builds itself from what each model reports
- 💬 **Tells you why**: the switcher's remarks ("DVE unavailable", "Cannot record: disk not formatted") in one sensor and event, not in your log
- 🔒 **Local only**: its own implementation of the ATEM protocol, no cloud, no SDK, no extra Python packages

## What you get

| Section | Entities |
|---|---|
| **Always** | connection, model, IP address, video mode, power supplies, mixer message, **input on air**; on streaming/recording models: on air and record switches with status, stream bitrate, cache and *streaming since*, recording time left |
| **Switching** <sub>(on by default)</sub> | program/preview per M/E, cut, auto, fade to black, transition style (with its rate), upstream and downstream keyers, aux outputs, multiview windows, macros |
| **Media** <sub>(opt-in)</sub> | still or clip per media player |
| **Audio** <sub>(opt-in)</sub> | per channel: a **strip** (fader, with pan, gain, delay, EQ, expander, compressor and limiter as attributes) and its **AFV** select (off, on, audio follow video) |
| **Camera** <sub>(opt-in, per camera)</sub> | per camera: one entity showing its tally (on air, preview, off air), with iris (f-stop), focus, zoom, gain, white balance, shutter, ND filter, detail and full shading as attributes |

Names start with their section (*Switching ME1 Program*, *Audio Mic 1*, *Camera 1*),
so each section stays together on the device page. Names are translated
(English and Dutch); the parts that come from the switcher, like input and
macro names, follow renames in ATEM Software Control. Everything that has no
entity of its own is set with an [action](#actions).

<details>
<summary><b>All entities and attributes in detail</b></summary>

**Always**
- **Connection** (binary sensor): off when the switcher is unreachable. **Model**, **Video mode**, **IP address** (with port and unique id; the unique id is also the device's serial number) and **Power supply** (one per input; two on dual-supply models).
- **Input on air** (sensor): the sources on air from the switcher's own tally, for example `2`, or `2, 5` during a mix or with a keyer on air. External inputs by number, other sources (media players, colors) by short name. Attributes: `names`, `preview`, `preview_names`.
- **Mixer message** (sensor): see [Mixer messages](#mixer-messages). Shows *Ready* after start-up and after reconnecting.
- **On air (streaming)** (switch) with the stream settings stored in the switcher; **Streaming** (idle, connecting, streaming, stopping); **Stream bitrate** (Mbit/s) and **Stream cache used** (%) while streaming; **Streaming since** (timestamp, shown as the running duration).
- **Record** (switch); **Recording** (idle, recording, stopping, with disk status and disks as attributes); **Recording time left** (minutes).

**Switching**
- **ME*n* Program** / **Preview** (selects): only the sources this M/E accepts. **AUX *nn*** (selects): one per output, each listing only the sources allowed there.
- **ME*n* Cut** / **Auto** (buttons), **Key *k*** and **DSK *k*** (switches).
- **ME*n* Transition style** (select): mix, dip, wipe, and DVE/stinger on models that have them. Attributes: `rate` (frames), `duration` (`seconds:frames`), `next_transition`.
- **ME*n* Fade to black** (switch), attributes `rate` and `duration`. **ME*n* In transition** (binary sensor).
- **Macro *nnn* *name*** (buttons, following renames; new macros appear without a restart), **Stop macro**, **Macro running**.
- **Multiview *m* Window *nn*** (selects, configuration entities, disabled by default).

**Media**: **Media player *n*** (select): the still or clip it holds.

**Audio**, per channel (dual mono gets L and R)
- **Audio *input*** (number, the strip): the fader in dB. Attributes: `on_air` (mixed into the program audio, from the switcher's audio tally), `pan` (−100 % left … +100 % right); Fairlight also `gain`, `delay` and `max_delay` (frames, only on inputs with a delay, such as the microphone inputs of ATEM Mini models), `eq`, `eq_gain`, `makeup_gain`, `expander`, `compressor` with `compressor_threshold`, `_ratio`, `_attack`, `_hold`, `_release`, and `limiter` with `limiter_threshold`, `_attack`, `_hold`, `_release`.
- **Audio *input* AFV** (select): off, on or AFV; inputs that cannot follow video only offer off and on.
- Strip and AFV names follow a rename in ATEM Software Control right away.
- The classic audio mixer has no gain, delay, EQ or dynamics. Audio meters are not available, and neither is +48 V phantom power yet (not on the tested switchers).

**Camera** — the switcher passes camera control to Blackmagic cameras over the SDI return (HDMI on ATEM Mini models); camera *n* is the camera on input *n*. That link is one-way, so you choose the cameras yourself. The switcher echoes every value, so the entities follow panels and ATEM Software Control too; a value nobody set since start-up shows as unknown.
- **Camera *n*** (sensor): the tally of its input: *On air*, *Preview* or *Off air*. Attributes: `iris` (f-number, e.g. 2.8), `focus` (0 near … 100 far; the lens does not report a distance), `zoom` (%), `gain` (dB), `white_balance` (K), `tint`, `shutter` (1/x), `nd_filter` (stops; only cameras with built-in ND filters use it), `detail`, and shading: `lift_`, `gamma_`, `gain_`, `offset_` for `r`, `g`, `b`, `y`, plus `contrast`, `pivot`, `luma_mix`, `hue`, `saturation`. In camera control panel terms: pedestal is `lift_y`, black balance R/B is `lift_r` / `lift_b`, white balance R/B is `gain_r` / `gain_b`. A value the switcher has not reported yet is empty (unknown), never a guessed default.

Detail attributes are kept out of the recorder; the states (fader, tally) and `on_air` are recorded.

</details>

## Use cases

- 📱 **A wall tablet for a volunteer operator**: program and preview as tiles, macros as big buttons, fade to black one tap away.
- 🔴 **Tally lights**: an automation turns a smart light red when *Camera 2* is on air and green on preview.
- ⏺️ **Unattended recordings and streams**: start recording when the service begins, stop it afterwards, get a notification when the disk is full.
- 🎚️ **Remote audio and shading**: ride a fader or shade a camera from a phone in the room, with the tile features.
- 👀 **A status screen**: in monitor only, show what is on air next to the operator, without any risk of touching the switcher.
- 🧩 **One button for a whole scene**: an automation or script fires an ATEM macro together with lights, a projector or a HyperDeck.

## Intended use: tiles

Each strip and each camera is meant to be one tile on a dashboard, the way a
technician sees it. The integration brings its own **tile features**: open a
tile card, choose *Add feature*, and the ATEM features that fit that entity
appear in the list, next to Home Assistant's own.

<img src="https://raw.githubusercontent.com/Videobarista/blackmagic-atem-ha/main/tile-example.png" alt="A camera tile and a Fairlight audio strip tile with the ATEM tile features" width="465">

| Tile entity | Features to add |
|---|---|
| Audio strip (*Audio Mic 1*) | **Numeric input** (the fader, Home Assistant's own), **ATEM pan**, and for Fairlight **ATEM gain**, **ATEM EQ / dynamics** (EQ, expander, compressor and limiter on/off), **ATEM compressor** (on/off, pick threshold, ratio, attack, hold, release or make-up and set it), **ATEM limiter** (on/off, pick threshold, attack, hold or release), **ATEM delay** (inputs with a delay) |
| Audio strip AFV (*Audio Mic 1 AFV*) | **Select options** (Home Assistant's own) |
| Camera (*Camera 1*) | **ATEM iris** (third stops and auto iris), **ATEM focus** (with auto focus), **ATEM white balance** (with auto white balance), **ATEM camera gain**, **ATEM shutter**, **ATEM ND filter** (Clear, 2, 4, 6 stops), the paint controls **ATEM pedestal**, **ATEM black balance R** / **B**, **ATEM white balance R** / **B** and **ATEM saturation** (one row each, slider with fine − / + steps), and **ATEM shading** for the rest (pick gamma, gain Y, offset, contrast, hue … and set it, ↺ resets all shading) |

To also *show* values in the tile, use the tile's **State content** setting: it
lists every attribute of the entity to pick from. Useful ones: `on_air` and
`pan` for a strip (`compressor`, `compressor_threshold` on Fairlight), and
`iris`, `white_balance`, `gain` and `shutter` for a camera.

```yaml
# An audio strip: fader, pan and dynamics; on air and pan shown next to the fader
type: tile
entity: number.studio_atem_audio_mic_1
state_content:
  - state
  - on_air
  - pan
features:
  - type: numeric-input
    style: slider
  - type: custom:atem-pan
  - type: custom:atem-dynamics
  - type: custom:atem-compressor
```

```yaml
# A camera: tally as state, iris and white balance shown and controlled
type: tile
entity: sensor.studio_atem_camera_1
state_content:
  - state
  - iris
  - white_balance
features:
  - type: custom:atem-iris
  - type: custom:atem-white-balance
  - type: custom:atem-camera-gain
  - type: custom:atem-shutter
  - type: custom:atem-nd
  - type: custom:atem-pedestal
  - type: custom:atem-black-r
  - type: custom:atem-black-b
  - type: custom:atem-white-r
  - type: custom:atem-white-b
  - type: custom:atem-saturation
  - type: custom:atem-shading
```

```yaml
# What is on air, at a glance
type: tile
entity: sensor.studio_atem_input_on_air
```

<sub>The tile features come with the integration (no separate install) and are loaded on every dashboard. After an update, reload the browser once if a feature does not appear.</sub>

## Actions

| Action | Target | Sets |
|---|---|---|
| `blackmagic_atem.set_audio` | audio strip | fader, pan, gain, delay, EQ on/off, EQ gain, make-up gain |
| `blackmagic_atem.set_compressor` | audio strip (Fairlight) | on/off, threshold, ratio, attack, hold, release |
| `blackmagic_atem.set_expander` | audio strip (Fairlight) | on/off |
| `blackmagic_atem.set_limiter` | audio strip (Fairlight) | on/off, threshold, attack, hold, release |
| `blackmagic_atem.set_camera` | camera | iris (f-number), focus, zoom, gain, white balance, tint, shutter, ND filter, detail, all shading values |
| `blackmagic_atem.camera_action` | camera | auto focus, auto iris, auto white balance, reset shading |
| `blackmagic_atem.set_rates` | transition style or fade to black | transition rate, fade to black rate (frames) |

Only the values you give change. For example:

```yaml
action: blackmagic_atem.set_compressor
target:
  entity_id: number.studio_atem_audio_mic_1
data:
  enabled: true
  threshold: -20
  ratio: 4
```

A camera value is sent together with the values that share its camera parameter
(white balance with tint, each of lift, gamma, gain and offset as R, G, B and Y,
hue with saturation, contrast with pivot). When the switcher has not reported
those yet, `set_camera` sends nothing and asks you to give them too, so a camera
never jumps to a setting nobody chose. In the tile features, the − / + buttons and
the paint and shading sliders stay disabled until the switcher has reported the value.

## Monitor only

Turn on **Monitor only** when adding the switcher (or later under *Configure*)
to watch a switcher without being able to touch it: every select, number and
switch becomes a read-only sensor with the same attributes, buttons are left
out, and the actions refuse (the ATEM tile features of a camera then only
show values). Handy for a status screen, tally lights or logging, next to an
operator who works on the panel.

## Supported devices

Blackmagic ATEM switchers that ATEM Software Control controls over the network
(the ATEM protocol on UDP port 9910), with protocol 2.28 or newer. The
integration builds itself from what each model reports (M/Es, keyers, aux
outputs, audio mixer, media players, streaming and recording), so there is no
list of models in the code. Tested on:

| Switcher | Protocol | |
|---|---|---|
| ATEM Mini Extreme | 2.32 (firmware 10.3) | 1 M/E, Fairlight audio |
| ATEM 2 M/E Production Studio 4K | 2.30 | 2 M/E, classic audio, dual power supply |

<sub>Older models are untested (their dropdowns fall back to a list by source type). Camera control was tested without cameras connected (the switchers accept and echo every value); the stream bitrate and recording to a disk were not tested on hardware yet.</sub>

## Known limitations

- **No password, no encryption**: that is the ATEM protocol itself; only the network protects the switcher (see [Security](#security)).
- **One client slot**: the integration uses one of the switcher's connections, like a panel or ATEM Software Control does.
- **Settings are lost at power-off** unless the switcher's startup state is saved in ATEM Software Control (*File → Save Startup State*). The integration never saves it for you.
- **Camera control is one-way**: the switcher cannot tell which cameras are connected, values are unknown until the switcher reports them, and a lens does not report its focus distance (focus is 0 … 100).
- **Not available**: audio meters, +48 V phantom power (not on the tested switchers), uploading stills or clips to the media pool, streaming settings such as the service and key (set those in ATEM Software Control; the key is never shown).
- **Large switchers give many entities**: hence the sections, the attributes per strip and camera, and multiview windows disabled by default.

## Troubleshooting

- **Not discovered**: discovery uses mDNS, which does not cross VLANs or routers. Add the switcher by hand with its IP address.
- **"Cannot reach the ATEM"** when adding: check that UDP port 9910 is open between Home Assistant and the switcher, and that the switcher has a free client slot (close an ATEM Software Control or panel connection to test).
- **Entities unavailable**: the switcher is off or unreachable. The **Connection** sensor shows *off*, the log gets one info line, and the integration reconnects by itself; nothing to do.
- **An action is refused**: the message says why, for example monitor only, a classic audio mixer without dynamics, or a camera value the switcher has not reported yet.
- **"DVE unavailable" and similar**: that is the switcher refusing, shown in **Mixer message**; not an error of the integration.
- **Changes gone after a restart of the switcher**: save the startup state in ATEM Software Control.
- **Still stuck**: download the diagnostics (device page → ⋮ → *Download diagnostics*; the address and id are redacted) and turn on debug logging:

  ```yaml
  logger:
    logs:
      custom_components.blackmagic_atem: debug
  ```

  Then open an issue with both.

## Keeping the database small

The detail attributes of strips and cameras are already kept out of the
recorder, and the recorder only stores a change. To keep a whole section out of
the history anyway, exclude it in `configuration.yaml` (the section is part of
every entity id; replace `studio_atem` with the name of your switcher):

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
      - sensor.atem_mini_extreme_input_on_air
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

## How data is updated

- **Push, not polling.** The switcher sends its full state on connect and every change afterwards; changes are bundled for 50 ms and an entity is only written when what it shows changed. Per-frame timecode is ignored.
- **Switched off is normal.** Entities become unavailable and the integration reconnects in the background (2 s up to 60 s). Also when the switcher is off while Home Assistant starts: the entities come from the capabilities stored at the last connection.
- **Leaving cleanly.** The protocol has no goodbye; the switcher frees the slot about 5 s after the last acknowledgement.
- **Settings live in the switcher.** Home Assistant only sends what you change and never sets anything on connect. An ATEM forgets changes (AFV, levels, camera settings) when it is switched off, unless you save its startup state in ATEM Software Control (*File → Save Startup State*).
- **Layout changes.** Renamed sources and new macros are picked up live; a different layout (more M/Es, keyers, outputs) reloads the entry by itself.
- **New address.** Discovery follows a switcher to a new IP address, after the new address confirms the switcher's unique id.
- **Removal.** Delete the entry under Devices & Services, then remove the integration in the Marketplace. The small capabilities file in `.storage` goes with the entry.

<a id="security"></a>
<details>
<summary><b>Security</b></summary>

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

</details>

<a id="local-only"></a><a id="quality-scale"></a>
<details>
<summary><b>Local only and quality scale</b></summary>

The integration only talks to your switcher. `scripts/check_local_only.py` (the **Local only** badge) checks the manifest and code: local IoT class, no cloud, no extra packages, no listeners or HTTP clients, only UDP sockets to one remote address, no hard-coded addresses. The bundled tile features are one JavaScript file served by Home Assistant's own web server; the check makes sure it makes no network calls and contains no addresses. The tests also record every socket opened and check that each goes to the address you entered.

Aligned with the Home Assistant quality scale **Gold** (a self-assessment; Home Assistant only grades core integrations), see [`quality_scale.yaml`](custom_components/blackmagic_atem/quality_scale.yaml): every Bronze, Silver and Gold rule is done or exempt with a reason. One deliberate deviation: setup does not fail while a switcher is switched off, because in a studio that is normal. Not applicable: re-authentication (the ATEM has no password), repair issues (nothing needs your action) and dynamic or stale devices (one device per switcher; new inputs and macros appear as entities, removed ones are cleaned up).

</details>

## License

[MIT](LICENSE) © 2026 Videobarista.

<sub>Blackmagic Design, ATEM and Fairlight are trademarks of Blackmagic Design Pty Ltd. This is an independent community integration, not affiliated with or endorsed by Blackmagic Design. The protocol implementation is our own; the Blackmagic Switchers SDK was only used as a reference for the feature model, and none of its code is included.</sub>

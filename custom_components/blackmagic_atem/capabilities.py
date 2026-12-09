"""What a switcher can do, as a snapshot that survives restarts.

Entities are created from this snapshot. It is taken from the live state on
every connect and stored, so a switcher that is switched off while Home
Assistant starts still gets all its entities (shown as unavailable) instead
of a failed setup.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .atem import (
    AUDIO_PORT_NAMES,
    CLASSIC_MIX_OPTIONS,
    FAIRLIGHT_MIX_OPTIONS,
    AtemState,
    power_supply_count,
)


@dataclass
class Capabilities:
    """Snapshot of a switcher's features and names."""

    product_name: str
    model_id: int | None = None
    protocol: str | None = None
    unique_id: str | None = None
    mix_effects: int = 0
    keyers: dict[int, int] = field(default_factory=dict)
    dsks: int = 0
    aux_outputs: int = 0
    multiviewers: int = 0
    multiview_windows: int = 0
    power_supplies: int = 1
    has_streaming: bool = False
    has_recording: bool = False
    audio_mixer: str | None = None
    labels: dict[int, str] = field(default_factory=dict)
    me_sources: dict[int, list[int]] = field(default_factory=dict)
    aux_sources: dict[int, list[int]] = field(default_factory=dict)
    multiview_sources: list[int] = field(default_factory=list)
    macros: dict[int, str] = field(default_factory=dict)
    macro_slots: int = 0
    # Audio channels: {"key", "kind", "index", "source", "label", "options"}.
    audio: list[dict[str, Any]] = field(default_factory=list)
    media_players: int = 0
    stills: dict[int, str] = field(default_factory=dict)
    clips: dict[int, str] = field(default_factory=dict)
    # Camera ids (one per external input), for choosing cameras.
    cameras: list[int] = field(default_factory=list)
    # Transition styles the switcher has: mix, dip, wipe always; DVE and stinger when present.
    transition_styles: list[int] = field(default_factory=lambda: [0, 1, 2, 3])

    @classmethod
    def from_state(cls, state: AtemState) -> Capabilities:
        """Build a snapshot from a complete switcher state."""
        topology = state.topology
        mix_effects = topology.mix_effects if topology else len(state.program)
        aux_outputs = topology.aux_outputs if topology else len(state.aux)
        dsks = topology.downstream_keyers if topology else len(state.dsk_on_air)
        multiviewers = 0
        if state.multiview:
            multiviewers = max(mv for mv, _window in state.multiview) + 1
        if topology and topology.multiviewers is not None:
            multiviewers = min(multiviewers or topology.multiviewers, topology.multiviewers)
        windows = state.multiview_windows or (
            max((w for _mv, w in state.multiview), default=-1) + 1
        )
        return cls(
            product_name=state.product_name or "ATEM",
            model_id=state.model_id,
            protocol=("{}.{}".format(*state.protocol_version) if state.protocol_version else None),
            unique_id=state.unique_id,
            mix_effects=mix_effects,
            keyers={me: state.me_keyers.get(me, 0) for me in range(mix_effects)},
            dsks=dsks,
            aux_outputs=aux_outputs,
            multiviewers=multiviewers,
            multiview_windows=windows,
            power_supplies=power_supply_count(state.model_id),
            has_streaming=state.streaming is not None,
            has_recording=state.recording is not None,
            audio_mixer=state.audio_mixer,
            labels=unique_labels(state),
            me_sources={
                me: sorted(s.source_id for s in state.sources_for_me(me))
                for me in range(mix_effects)
            },
            aux_sources={
                aux: sorted(s.source_id for s in state.sources_for_aux(aux))
                for aux in range(aux_outputs)
            },
            multiview_sources=sorted(s.source_id for s in state.sources_for_multiview()),
            macros={macro.index: macro.name for macro in state.macros_in_use()},
            macro_slots=state.macro_slots or 0,
            audio=audio_channels(state),
            media_players=topology.media_players if topology else len(state.media_players),
            stills=dict(sorted(state.stills.items())),
            clips=dict(sorted(state.clips.items())),
            cameras=state.camera_ids(),
            transition_styles=_transition_styles(state),
        )

    def structure(self) -> tuple[Any, ...]:
        """The parts that decide which entities exist (a change needs a reload)."""
        return (
            self.mix_effects,
            tuple(sorted(self.keyers.items())),
            self.dsks,
            self.aux_outputs,
            self.multiviewers,
            self.multiview_windows,
            self.power_supplies,
            self.has_streaming,
            self.has_recording,
            tuple(channel["key"] for channel in self.audio),
            self.media_players,
        )

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly form for storage."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Capabilities:
        """Rebuild from storage (JSON turns int keys into strings)."""

        def int_keys(value: Any) -> dict[int, Any]:
            return {int(k): v for k, v in (value or {}).items()}

        known = {name for name in cls.__dataclass_fields__}
        values = {k: v for k, v in data.items() if k in known}
        for name in (
            "keyers",
            "labels",
            "me_sources",
            "aux_sources",
            "macros",
            "stills",
            "clips",
        ):
            values[name] = int_keys(values.get(name))
        values["product_name"] = str(values.get("product_name") or "ATEM")
        return cls(**values)

    def label(self, source_id: int) -> str:
        """Display name of a source."""
        return self.labels.get(source_id, f"Source {source_id}")


def _transition_styles(state: AtemState) -> list[int]:
    topology = state.topology
    if topology is None:
        return [0, 1, 2, 3]
    return [0, 1, 2] + ([3] if topology.dves else []) + ([4] if topology.stingers else [])


def unique_labels(state: AtemState) -> dict[int, str]:
    """Source names, made unique by adding the id where two sources share a name."""
    counts: dict[str, int] = {}
    for source in state.sources.values():
        counts[source.label] = counts.get(source.label, 0) + 1
    return {
        source_id: source.label if counts[source.label] == 1 else f"{source.label} ({source_id})"
        for source_id, source in sorted(state.sources.items())
    }


def audio_label(state: AtemState, index: int, source_type: int, port_type: int) -> str:
    """Name of an audio input: its video source, media player, mic or connector."""
    if source_type == 1:
        return f"Media Player {index - 2000 if 2000 < index < 3000 else index}"
    if source_type == 0 and index in state.sources:
        return state.sources[index].label
    if 1300 < index < 1400:
        return f"Mic {index - 1300}"
    port = AUDIO_PORT_NAMES.get(port_type)
    if port:
        return port if index % 100 <= 1 else f"{port} {index % 100}"
    return f"Audio {index}"


def audio_channels(state: AtemState) -> list[dict[str, Any]]:
    """Audio channels with their mix options (classic or Fairlight)."""
    channels: list[dict[str, Any]] = []
    for index, audio in sorted(state.classic_audio.items()):
        options = ["off", "on"] if audio.source_type == 2 else list(CLASSIC_MIX_OPTIONS.values())
        channels.append(
            {
                "key": f"audio_{index}",
                "kind": "classic",
                "index": index,
                "source": None,
                "label": audio_label(state, index, audio.source_type, audio.port_type),
                "options": options,
            }
        )
    by_input: dict[int, list[int]] = {}
    for index, source in sorted(state.fairlight_sources):
        by_input.setdefault(index, []).append(source)
    for index, sources in sorted(by_input.items()):
        audio = state.fairlight_inputs.get(index)
        label = audio_label(
            state, index, audio.source_type if audio else 0, audio.port_type if audio else 0
        )
        for position, source in enumerate(sorted(sources)):
            suffix = ""
            if len(sources) == 2:
                suffix = " L" if position == 0 else " R"
            elif len(sources) > 2:
                suffix = f" {position + 1}"
            supported = state.fairlight_sources[(index, source)].supported_mix_options
            channels.append(
                {
                    "key": f"audio_{index}_{abs(source)}",
                    "kind": "fairlight",
                    "index": index,
                    "source": source,
                    "label": label + suffix,
                    "options": [
                        name for bit, name in FAIRLIGHT_MIX_OPTIONS.items() if supported & bit
                    ],
                    "max_delay": state.fairlight_sources[(index, source)].max_delay,
                }
            )
    return channels

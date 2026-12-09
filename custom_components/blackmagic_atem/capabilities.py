"""What a switcher can do, as a snapshot that survives restarts.

Entities are created from this snapshot. It is taken from the live state on
every connect and stored, so a switcher that is switched off while Home
Assistant starts still gets all its entities (shown as unavailable) instead
of a failed setup.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from .atem import AtemState, power_supply_count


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
        for name in ("keyers", "labels", "me_sources", "aux_sources", "macros"):
            values[name] = int_keys(values.get(name))
        values["product_name"] = str(values.get("product_name") or "ATEM")
        return cls(**values)

    def label(self, source_id: int) -> str:
        """Display name of a source."""
        return self.labels.get(source_id, f"Source {source_id}")


def unique_labels(state: AtemState) -> dict[int, str]:
    """Source names, made unique by adding the id where two sources share a name."""
    counts: dict[str, int] = {}
    for source in state.sources.values():
        counts[source.label] = counts.get(source.label, 0) + 1
    return {
        source_id: source.label if counts[source.label] == 1 else f"{source.label} ({source_id})"
        for source_id, source in sorted(state.sources.items())
    }

"""Evidence-backed state for findings and derived attack paths.

This module is deliberately transport-neutral.  It records what was observed
and where it came from; it does not authenticate the source or perform a
validation action on its own.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from time import time
from typing import Any


class EvidenceState(StrEnum):
    DETECTED = "detected"
    CANDIDATE = "candidate"
    VALIDATION_PENDING = "validation-pending"
    CONFIRMED = "confirmed"
    INCONCLUSIVE = "inconclusive"
    BLOCKED = "blocked"
    FIXED = "fixed"
    STILL_VULNERABLE = "still-vulnerable"


EVIDENCE_STATES = frozenset(state.value for state in EvidenceState)


@dataclass(frozen=True, slots=True)
class Evidence:
    """A bounded reference to an observation supporting a state."""

    evidence_id: str
    kind: str
    summary: str
    finding_ref: str = ""
    artifact_ref: str = ""

    def __post_init__(self) -> None:
        for name in ("evidence_id", "kind", "summary"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty text")

    def to_dict(self) -> dict[str, str]:
        return {
            "evidence_id": self.evidence_id,
            "kind": self.kind,
            "summary": self.summary,
            "finding_ref": self.finding_ref,
            "artifact_ref": self.artifact_ref,
        }


@dataclass(frozen=True, slots=True)
class Provenance:
    """Descriptive origin for an evidence item or derived assessment."""

    source: str
    source_id: str
    rule: str = ""
    observed_at: float | None = None

    def __post_init__(self) -> None:
        if not self.source.strip() or not self.source_id.strip():
            raise ValueError("source and source_id are required for provenance")
        if self.observed_at is not None and self.observed_at < 0:
            raise ValueError("observed_at must be non-negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "source_id": self.source_id,
            "rule": self.rule,
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True, slots=True)
class EvidenceStateRecord:
    """Current state plus the evidence and provenance for that state."""

    state: EvidenceState = EvidenceState.DETECTED
    evidence: tuple[Evidence, ...] = ()
    provenance: tuple[Provenance, ...] = ()
    reason: str = ""
    updated_at: float = field(default_factory=time)

    def __post_init__(self) -> None:
        state = self.state if isinstance(self.state, EvidenceState) else EvidenceState(self.state)
        object.__setattr__(self, "state", state)
        if state in {EvidenceState.CONFIRMED, EvidenceState.FIXED,
                     EvidenceState.STILL_VULNERABLE} and not self.evidence:
            raise ValueError(f"{state.value} requires evidence")
        if state is EvidenceState.BLOCKED and not self.reason.strip():
            raise ValueError("blocked state requires a reason")

    def transition(
        self,
        state: EvidenceState | str,
        *,
        evidence: tuple[Evidence, ...] | list[Evidence] = (),
        provenance: tuple[Provenance, ...] | list[Provenance] = (),
        reason: str = "",
        updated_at: float | None = None,
    ) -> EvidenceStateRecord:
        """Return a new record; existing evidence is never mutated or discarded."""
        return EvidenceStateRecord(
            state=EvidenceState(state),
            evidence=tuple(self.evidence) + tuple(evidence),
            provenance=tuple(self.provenance) + tuple(provenance),
            reason=reason,
            updated_at=time() if updated_at is None else updated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "evidence": [item.to_dict() for item in self.evidence],
            "provenance": [item.to_dict() for item in self.provenance],
            "reason": self.reason,
            "updated_at": self.updated_at,
        }

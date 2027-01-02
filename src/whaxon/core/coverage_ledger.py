"""Structured coverage ledger (A127), evidence-backed negative results (A128), and completeness (A130, A131)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

COVERAGE_OUTCOMES = frozenset({
    "tested_positive",
    "tested_negative",
    "skipped",
    "failed",
    "blocked_by_scope",
    "unsupported",
    "unrequested",
})


class CoverageLedgerError(ValueError):
    """Raised when a coverage record violates evidence or state rules."""


@dataclass(frozen=True)
class CoverageEntry:
    asset_id: str
    capability_id: str
    outcome: str
    evidence_ref: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.asset_id, str) or not self.asset_id.strip():
            raise CoverageLedgerError("asset_id and capability_id are required")
        if not isinstance(self.capability_id, str) or not self.capability_id.strip():
            raise CoverageLedgerError("asset_id and capability_id are required")
        if self.outcome not in COVERAGE_OUTCOMES:
            raise CoverageLedgerError(f"invalid coverage outcome: {self.outcome!r}")
        if not isinstance(self.evidence_ref, str):
            raise CoverageLedgerError("evidence_ref must be a string")
        if not isinstance(self.reason, str):
            raise CoverageLedgerError("reason must be a string")
        if self.outcome == "tested_negative" and not self.evidence_ref.strip():
            raise CoverageLedgerError(
                "tested_negative requires an explicit evidence_ref (A128)"
            )
        if self.outcome in {"skipped", "failed", "blocked_by_scope", "unsupported"} and not self.reason.strip():
            raise CoverageLedgerError(f"{self.outcome} requires a recorded reason")


@dataclass
class CoverageLedger:
    """Tracks per-asset, per-capability coverage without fabricating completeness."""

    _entries: dict[tuple[str, str], CoverageEntry] = field(default_factory=dict)
    _history: list[CoverageEntry] = field(default_factory=list)

    def record(self, entry: CoverageEntry) -> None:
        if not isinstance(entry, CoverageEntry):
            raise CoverageLedgerError("entry must be a CoverageEntry")
        # Keep the latest state for completeness calculations, while retaining
        # every submitted state transition for durable audit/reconciliation.
        self._history.append(entry)
        self._entries[(entry.asset_id, entry.capability_id)] = entry

    def entries(self) -> list[CoverageEntry]:
        return list(self._entries.values())

    def history(self) -> list[CoverageEntry]:
        """Return every recorded transition in insertion order."""
        return list(self._history)

    @staticmethod
    def _entry_to_dict(entry: CoverageEntry) -> dict[str, str]:
        return {
            "asset_id": entry.asset_id,
            "capability_id": entry.capability_id,
            "outcome": entry.outcome,
            "evidence_ref": entry.evidence_ref,
            "reason": entry.reason,
        }

    def to_dict(self) -> dict[str, Any]:
        """Return a versioned, JSON-compatible snapshot for persistence."""
        return {
            "schema_version": "whaxon.coverage-ledger.v1",
            "entries": [self._entry_to_dict(entry) for entry in self.entries()],
            "history": [self._entry_to_dict(entry) for entry in self._history],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CoverageLedger:
        """Restore a ledger and reject malformed or ambiguous snapshots."""
        if not isinstance(payload, Mapping):
            raise CoverageLedgerError("coverage ledger snapshot must be an object")
        if payload.get("schema_version") != "whaxon.coverage-ledger.v1":
            raise CoverageLedgerError("unsupported coverage ledger schema version")
        raw_history = payload.get("history")
        raw_entries = payload.get("entries")
        if not isinstance(raw_history, list) or not isinstance(raw_entries, list):
            raise CoverageLedgerError("coverage ledger entries and history must be lists")

        def decode(raw: Any) -> CoverageEntry:
            if not isinstance(raw, Mapping):
                raise CoverageLedgerError("coverage ledger entry must be an object")
            try:
                return CoverageEntry(
                    asset_id=raw["asset_id"],
                    capability_id=raw["capability_id"],
                    outcome=raw["outcome"],
                    evidence_ref=raw.get("evidence_ref", ""),
                    reason=raw.get("reason", ""),
                )
            except (KeyError, TypeError) as exc:
                raise CoverageLedgerError("coverage ledger entry is malformed") from exc

        history = [decode(raw) for raw in raw_history]
        entries = [decode(raw) for raw in raw_entries]
        current: dict[tuple[str, str], CoverageEntry] = {}
        for entry in history:
            current[(entry.asset_id, entry.capability_id)] = entry
        expected = {(entry.asset_id, entry.capability_id): entry for entry in entries}
        if current != expected:
            raise CoverageLedgerError("coverage ledger snapshot current state does not match history")
        restored = cls(_entries=current, _history=history)
        return restored

    def completeness_summary(self) -> dict[str, Any]:
        counts = Counter(e.outcome for e in self._entries.values())
        total = len(self._entries)
        executed = counts["tested_positive"] + counts["tested_negative"]
        omitted = total - executed
        return {
            "total_planned": total,
            "executed": executed,
            "omitted_or_incomplete": omitted,
            "completeness_ratio": round(executed / total, 4) if total > 0 else 0.0,
            "by_outcome": dict(sorted(counts.items())),
        }

    def asset_breakdown(self) -> dict[str, dict[str, int]]:
        out: dict[str, dict[str, int]] = {}
        for entry in self._entries.values():
            bucket = out.setdefault(entry.asset_id, {})
            bucket[entry.outcome] = bucket.get(entry.outcome, 0) + 1
        return out

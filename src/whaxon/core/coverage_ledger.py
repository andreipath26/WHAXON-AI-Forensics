"""Structured coverage ledger (A127), evidence-backed negative results (A128), and completeness (A130, A131)."""
from __future__ import annotations

from collections import Counter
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

    def record(self, entry: CoverageEntry) -> None:
        self._entries[(entry.asset_id, entry.capability_id)] = entry

    def entries(self) -> list[CoverageEntry]:
        return list(self._entries.values())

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

"""Finding review workflow state machine (A135)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

REVIEW_STATES = frozenset({
    "candidate",
    "triaged",
    "accepted_for_retest",
    "rejected_false_positive",
    "accepted_risk",
})

REVIEW_TRANSITIONS = {
    "candidate": frozenset({
        "triaged", "accepted_for_retest", "rejected_false_positive", "accepted_risk",
    }),
    "triaged": frozenset({
        "accepted_for_retest", "rejected_false_positive", "accepted_risk",
    }),
    "accepted_for_retest": frozenset({"triaged", "rejected_false_positive"}),
    "rejected_false_positive": frozenset({"triaged"}),
    "accepted_risk": frozenset({"triaged"}),
}


class FindingReviewError(ValueError):
    """Raised when a finding review transition is invalid."""


@dataclass
class FindingReviewEntry:
    finding_id: str
    status: str = "candidate"
    reviewer: str = ""
    reason: str = ""
    updated_at: float = field(default_factory=time.time)


@dataclass
class FindingReviewWorkflow:
    """Manages audited operator review transitions for findings."""

    _reviews: dict[str, FindingReviewEntry] = field(default_factory=dict)
    _history: dict[str, list[FindingReviewEntry]] = field(default_factory=dict)

    def current_status(self, finding_id: str) -> str:
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise FindingReviewError("finding_id is required")
        return self._reviews.get(finding_id.strip(), FindingReviewEntry(finding_id.strip())).status

    def transition(
        self,
        finding_id: str,
        *,
        status: str,
        reviewer: str,
        reason: str,
    ) -> FindingReviewEntry:
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise FindingReviewError("finding_id is required")
        if status not in REVIEW_STATES:
            raise FindingReviewError(f"invalid review status: {status!r}")
        if not isinstance(reviewer, str) or not isinstance(reason, str):
            raise FindingReviewError("reviewer and reason must be strings")
        if not reviewer.strip() or not reason.strip():
            raise FindingReviewError("reviewer and reason are required")
        finding_key = finding_id.strip()
        current = self.current_status(finding_key)
        if status not in REVIEW_TRANSITIONS[current]:
            raise FindingReviewError(
                f"invalid review transition: {current} -> {status}"
            )
        entry = FindingReviewEntry(
            finding_id=finding_key,
            status=status,
            reviewer=reviewer.strip(),
            reason=reason.strip(),
            updated_at=time.time(),
        )
        self._reviews[finding_key] = entry
        self._history.setdefault(finding_key, []).append(entry)
        return entry

    def history_for(self, finding_id: str) -> list[FindingReviewEntry]:
        """Return the append-only review decisions for one finding."""
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise FindingReviewError("finding_id is required")
        return list(self._history.get(finding_id.strip(), ()))

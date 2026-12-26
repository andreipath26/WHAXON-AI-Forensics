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

    def transition(
        self,
        finding_id: str,
        *,
        status: str,
        reviewer: str,
        reason: str,
    ) -> FindingReviewEntry:
        if status not in REVIEW_STATES:
            raise FindingReviewError(f"invalid review status: {status!r}")
        if not reviewer.strip() or not reason.strip():
            raise FindingReviewError("reviewer and reason are required")
        entry = FindingReviewEntry(
            finding_id=finding_id,
            status=status,
            reviewer=reviewer.strip(),
            reason=reason.strip(),
            updated_at=time.time(),
        )
        self._reviews[finding_id] = entry
        return entry

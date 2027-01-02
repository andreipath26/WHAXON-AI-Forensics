"""Finding review workflow state machine (A135)."""
from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass, field\nfrom itertools import pairwise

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

    def to_dict(self) -> dict[str, object]:
        """Return a versioned append-only review snapshot."""
        def encode(entry: FindingReviewEntry) -> dict[str, object]:
            return {
                "finding_id": entry.finding_id,
                "status": entry.status,
                "reviewer": entry.reviewer,
                "reason": entry.reason,
                "updated_at": entry.updated_at,
            }
        return {
            "schema_version": "whaxon.finding-review.v1",
            "reviews": {key: encode(value) for key, value in self._reviews.items()},
            "history": {
                key: [encode(entry) for entry in entries]
                for key, entries in self._history.items()
            },
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> "FindingReviewWorkflow":
        """Restore review state and reject inconsistent or tampered snapshots."""
        if not isinstance(payload, Mapping):
            raise FindingReviewError("finding review snapshot must be an object")
        if payload.get("schema_version") != "whaxon.finding-review.v1":
            raise FindingReviewError("unsupported finding review schema version")
        raw_reviews = payload.get("reviews")
        raw_history = payload.get("history")
        if not isinstance(raw_reviews, Mapping) or not isinstance(raw_history, Mapping):
            raise FindingReviewError("finding review reviews and history must be objects")

        def decode(raw: object, key: object) -> FindingReviewEntry:
            if not isinstance(key, str) or not key.strip() or not isinstance(raw, Mapping):
                raise FindingReviewError("finding review entry is malformed")
            finding_id = raw.get("finding_id")
            status = raw.get("status")
            reviewer = raw.get("reviewer")
            reason = raw.get("reason")
            updated_at = raw.get("updated_at")
            if finding_id != key or not isinstance(status, str) or status not in REVIEW_STATES:
                raise FindingReviewError("finding review identity or status is malformed")
            if not isinstance(reviewer, str) or not isinstance(reason, str) or not reviewer.strip() or not reason.strip():
                raise FindingReviewError("finding review reviewer and reason are required")
            if isinstance(updated_at, bool) or not isinstance(updated_at, (int, float)) or not math.isfinite(float(updated_at)) or float(updated_at) < 0:
                raise FindingReviewError("finding review timestamp is malformed")
            return FindingReviewEntry(
                finding_id=key.strip(), status=status, reviewer=reviewer.strip(),
                reason=reason.strip(), updated_at=float(updated_at),
            )

        restored = cls()
        for key, raw_entries in raw_history.items():
            if not isinstance(key, str) or not isinstance(raw_entries, list) or not raw_entries:
                raise FindingReviewError("finding review history is malformed")
            entries = [decode(raw, key) for raw in raw_entries]
            for previous, current in pairwise(entries):
                if current.status not in REVIEW_TRANSITIONS[previous.status] or current.updated_at < previous.updated_at:
                    raise FindingReviewError("finding review history transition is invalid")
            restored._history[key.strip()] = entries
            latest = entries[-1]
            raw_current = raw_reviews.get(key)
            if not isinstance(raw_current, Mapping) or decode(raw_current, key).status != latest.status or decode(raw_current, key).updated_at != latest.updated_at:
                raise FindingReviewError("finding review current state does not match history")
            restored._reviews[key.strip()] = latest
        if set(raw_reviews) != set(raw_history):
            raise FindingReviewError("finding review keys do not match history")
        return restored

    def history_for(self, finding_id: str) -> list[FindingReviewEntry]:
        """Return the append-only review decisions for one finding."""
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise FindingReviewError("finding_id is required")
        return list(self._history.get(finding_id.strip(), ()))

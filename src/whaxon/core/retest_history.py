"""Evidence quality checks (A137) and structured retest histories (A138)."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

RETEST_OUTCOMES = frozenset({"fixed", "still_vulnerable", "inconclusive"})


class EvidenceQualityError(ValueError):
    """Raised when finding evidence fails minimum quality checks."""


def validate_evidence_quality(
    *,
    evidence_refs: tuple[str, ...],
    has_request_context: bool,
    has_observation_marker: bool,
) -> dict[str, bool]:
    """Verify minimum evidence quality before verification or retest (A137)."""
    if not isinstance(evidence_refs, (tuple, list)) or not evidence_refs:
        raise EvidenceQualityError("at least one evidence_ref is required")
    if any(not isinstance(ref, str) or not ref.strip() for ref in evidence_refs):
        raise EvidenceQualityError("evidence_ref values must be non-empty strings")
    if not isinstance(has_request_context, bool) or not isinstance(has_observation_marker, bool):
        raise EvidenceQualityError("evidence quality flags must be booleans")
    if not has_observation_marker:
        raise EvidenceQualityError("observation marker is required")
    return {
        "has_evidence_refs": True,
        "has_observation_marker": True,
        "replayable_request_context": bool(has_request_context),
    }


@dataclass(frozen=True)
class RetestAttempt:
    attempt_id: str
    finding_id: str
    outcome: str
    reason: str
    evidence_ref: str
    recorded_at: float
    remediation_id: str | None = None
    state_before: str | None = None
    state_after: str | None = None


@dataclass
class RetestHistoryLedger:
    """Append-only chronological retest history per finding (A138)."""

    _attempts: dict[str, list[RetestAttempt]] = field(default_factory=dict)

    def record(
        self,
        *,
        attempt_id: str,
        finding_id: str,
        outcome: str,
        reason: str,
        evidence_ref: str,
        remediation_id: str | None = None,
        state_before: str | None = None,
        state_after: str | None = None,
    ) -> RetestAttempt:
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            raise ValueError("attempt_id is required")
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise ValueError("finding_id is required")
        if outcome not in RETEST_OUTCOMES:
            raise ValueError(f"invalid retest outcome: {outcome!r}")
        if not isinstance(reason, str) or not isinstance(evidence_ref, str):
            raise ValueError("reason and evidence_ref must be strings")
        if not reason.strip() or not evidence_ref.strip():
            raise ValueError("reason and evidence_ref are required")
        if remediation_id is not None and (
            not isinstance(remediation_id, str) or not remediation_id.strip()
        ):
            raise ValueError("remediation_id must be non-empty when supplied")
        if (state_before is None) != (state_after is None):
            raise ValueError("state_before and state_after must be supplied together")
        if state_before is not None and (
            not isinstance(state_before, str) or not state_before.strip()
            or not isinstance(state_after, str) or not state_after.strip()
        ):
            raise ValueError("state_before and state_after must be non-empty strings")
        finding_key = finding_id.strip()
        if any(item.attempt_id == attempt_id.strip() for item in self._attempts.get(finding_key, ())):
            raise ValueError(f"duplicate retest attempt_id: {attempt_id.strip()}")
        entry = RetestAttempt(
            attempt_id=attempt_id.strip(),
            finding_id=finding_key,
            outcome=outcome,
            reason=reason.strip(),
            evidence_ref=evidence_ref.strip(),
            recorded_at=time.time(),
            remediation_id=remediation_id.strip() if remediation_id else None,
            state_before=state_before,
            state_after=state_after,
        )
        self._attempts.setdefault(finding_key, []).append(entry)
        return entry

    def history_for(self, finding_id: str) -> list[RetestAttempt]:
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise ValueError("finding_id is required")
        return list(self._attempts.get(finding_id.strip(), ()))

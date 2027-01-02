"""Evidence quality checks (A137) and structured retest histories (A138)."""
from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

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

    def to_dict(self) -> dict[str, Any]:
        """Return a versioned append-only snapshot for restart/recovery."""
        return {
            "schema_version": "whaxon.retest-history.v1",
            "attempts": [
                {
                    "attempt_id": attempt.attempt_id,
                    "finding_id": attempt.finding_id,
                    "outcome": attempt.outcome,
                    "reason": attempt.reason,
                    "evidence_ref": attempt.evidence_ref,
                    "recorded_at": attempt.recorded_at,
                    "remediation_id": attempt.remediation_id,
                    "state_before": attempt.state_before,
                    "state_after": attempt.state_after,
                }
                for attempts in self._attempts.values()
                for attempt in attempts
            ],
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> RetestHistoryLedger:
        """Restore history and reject duplicate or tampered attempt records."""
        if not isinstance(payload, Mapping):
            raise ValueError("retest history snapshot must be an object")
        if payload.get("schema_version") != "whaxon.retest-history.v1":
            raise ValueError("unsupported retest history schema version")
        raw_attempts = payload.get("attempts")
        if not isinstance(raw_attempts, list):
            raise ValueError("retest history attempts must be a list")
        restored = cls()
        seen: set[str] = set()
        for raw in raw_attempts:
            if not isinstance(raw, Mapping):
                raise ValueError("retest history attempt must be an object")
            attempt_id = raw.get("attempt_id")
            if not isinstance(attempt_id, str) or not attempt_id.strip():
                raise ValueError("attempt_id is required")
            if attempt_id.strip() in seen:
                raise ValueError(f"duplicate retest attempt_id: {attempt_id.strip()}")
            recorded_at = raw.get("recorded_at")
            if isinstance(recorded_at, bool) or not isinstance(recorded_at, (int, float)):
                raise ValueError("recorded_at must be numeric")
            try:
                entry = RetestAttempt(
                    attempt_id=attempt_id.strip(),
                    finding_id=raw["finding_id"].strip(),
                    outcome=raw["outcome"],
                    reason=raw["reason"].strip(),
                    evidence_ref=raw["evidence_ref"].strip(),
                    recorded_at=float(recorded_at),
                    remediation_id=(
                        raw["remediation_id"].strip()
                        if isinstance(raw.get("remediation_id"), str) and raw.get("remediation_id")
                        else None
                    ),
                    state_before=raw.get("state_before"),
                    state_after=raw.get("state_after"),
                )
            except (KeyError, AttributeError, TypeError, ValueError) as exc:
                raise ValueError("retest history attempt is malformed") from exc
            if not entry.finding_id or entry.outcome not in RETEST_OUTCOMES or not entry.reason or not entry.evidence_ref:
                raise ValueError("retest history attempt is malformed")
            if (entry.state_before is None) != (entry.state_after is None):
                raise ValueError("state_before and state_after must be supplied together")
            restored._attempts.setdefault(entry.finding_id, []).append(entry)
            seen.add(entry.attempt_id)
        return restored

"""Immutable, review-only audit records for the P8 remediation lifecycle.

This module records what happened (or was claimed to happen); it does not
apply remediation, validate a target, perform rollback, or use the network.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from whaxon.core.remediation import (
    RemediationApproval,
    RemediationProposal,
    ValidationResult,
)

AuditStatus = Literal[
    "proposed", "validated", "approved", "applied", "verified",
    "failed", "uncertain", "rolled_back",
]
_STATUSES = frozenset({
    "proposed", "validated", "approved", "applied", "verified",
    "failed", "uncertain", "rolled_back",
})
_TERMINAL = frozenset({"verified", "failed", "rolled_back"})


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _optional_text(value: Any, name: str) -> str | None:
    if value is None or value == "":
        return None
    return _text(value, name)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _freeze(value: Any) -> Any:
    """Copy mutable JSON-shaped input into immutable values."""
    if isinstance(value, dict):
        return tuple(sorted((str(key), _freeze(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple, set, frozenset)):
        return tuple(_freeze(item) for item in value)
    return value


def _unfreeze(value: Any) -> Any:
    if isinstance(value, tuple):
        if all(isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str)
               for item in value):
            return {key: _unfreeze(item) for key, item in value}
        return [_unfreeze(item) for item in value]
    return value


@dataclass(frozen=True, slots=True)
class FindingProvenance:
    """Stable finding identity and the evidence origin used by the audit."""

    finding_id: str
    source_type: str
    source_id: str
    evidence_refs: tuple[str, ...] = ()
    source_digest: str | None = None
    observed_at: str | None = None

    def __post_init__(self) -> None:
        _text(self.finding_id, "finding_id")
        _text(self.source_type, "source_type")
        _text(self.source_id, "source_id")
        if not isinstance(self.evidence_refs, tuple) or any(
            not isinstance(ref, str) or not ref.strip() for ref in self.evidence_refs
        ):
            raise ValueError("evidence_refs must be a tuple of non-empty strings")
        _optional_text(self.source_digest, "source_digest")
        _optional_text(self.observed_at, "observed_at")

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id, "source_type": self.source_type,
            "source_id": self.source_id, "evidence_refs": list(self.evidence_refs),
            "source_digest": self.source_digest, "observed_at": self.observed_at,
        }


@dataclass(frozen=True, slots=True)
class ApplicationOutcome:
    """An externally supplied application report; it never performs application."""

    outcome_id: str
    state: Literal["applied", "failed", "uncertain"]
    reported_by: str
    reason: str = ""
    changed_refs: tuple[str, ...] = ()
    recorded_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        _text(self.outcome_id, "outcome_id")
        if self.state not in {"applied", "failed", "uncertain"}:
            raise ValueError("application state must be applied, failed, or uncertain")
        _text(self.reported_by, "reported_by")
        if not isinstance(self.changed_refs, tuple) or any(
            not isinstance(ref, str) or not ref.strip() for ref in self.changed_refs
        ):
            raise ValueError("changed_refs must be a tuple of non-empty strings")

    def to_dict(self) -> dict[str, Any]:
        return {"outcome_id": self.outcome_id, "state": self.state,
                "reported_by": self.reported_by, "reason": self.reason,
                "changed_refs": list(self.changed_refs), "recorded_at": self.recorded_at}


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """An externally supplied post-application verification report."""

    verification_id: str
    state: Literal["verified", "failed", "uncertain"]
    reported_by: str
    reason: str = ""
    recorded_at: str = field(default_factory=_now)

    def __post_init__(self) -> None:
        _text(self.verification_id, "verification_id")
        if self.state not in {"verified", "failed", "uncertain"}:
            raise ValueError("verification state must be verified, failed, or uncertain")
        _text(self.reported_by, "reported_by")

    def to_dict(self) -> dict[str, Any]:
        return {"verification_id": self.verification_id, "state": self.state,
                "reported_by": self.reported_by, "reason": self.reason,
                "recorded_at": self.recorded_at}


@dataclass(frozen=True, slots=True)
class RecoveryState:
    """Rollback/recovery evidence, not a rollback command or authorization."""

    state: Literal["not_started", "available", "rolled_back", "failed", "uncertain"] = "not_started"
    recovery_id: str | None = None
    reported_by: str | None = None
    reason: str = ""
    recorded_at: str | None = None

    def __post_init__(self) -> None:
        if self.state not in {"not_started", "available", "rolled_back", "failed", "uncertain"}:
            raise ValueError("unsupported recovery state")
        if self.state in {"available", "rolled_back", "failed", "uncertain"}:
            _text(self.recovery_id, "recovery_id")
            _text(self.reported_by, "reported_by")

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state, "recovery_id": self.recovery_id,
                "reported_by": self.reported_by, "reason": self.reason,
                "recorded_at": self.recorded_at}


@dataclass(frozen=True, slots=True)
class RemediationAuditRecord:
    """A complete immutable chain of remediation evidence and lifecycle state."""

    audit_id: str
    finding: FindingProvenance
    proposal_id: str
    validation: ValidationResult | None = None
    approval: RemediationApproval | None = None
    application: ApplicationOutcome | None = None
    verification: VerificationResult | None = None
    recovery: RecoveryState = field(default_factory=RecoveryState)
    status: AuditStatus = "proposed"
    recorded_at: str = field(default_factory=_now)
    metadata: tuple[tuple[str, Any], ...] = ()

    def __post_init__(self) -> None:
        _text(self.audit_id, "audit_id")
        if not isinstance(self.finding, FindingProvenance):
            raise TypeError("finding must be FindingProvenance")
        _text(self.proposal_id, "proposal_id")
        if self.validation is not None and not isinstance(self.validation, ValidationResult):
            raise TypeError("validation must be ValidationResult")
        if self.approval is not None and not isinstance(self.approval, RemediationApproval):
            raise TypeError("approval must be RemediationApproval")
        if self.application is not None and not isinstance(self.application, ApplicationOutcome):
            raise TypeError("application must be ApplicationOutcome")
        if self.verification is not None and not isinstance(self.verification, VerificationResult):
            raise TypeError("verification must be VerificationResult")
        if not isinstance(self.recovery, RecoveryState):
            raise TypeError("recovery must be RecoveryState")
        if self.status not in _STATUSES:
            raise ValueError(f"unsupported audit status: {self.status}")
        if self.status in {"validated", "approved", "applied", "verified"} and self.validation is None:
            raise ValueError("validated-or-later audit status requires validation")
        if self.status in {"approved", "applied", "verified"} and (
            self.approval is None or self.approval.state != "approved"
        ):
            raise ValueError("approved-or-later audit status requires approved identity")
        if self.status == "applied" and self.application is None:
            raise ValueError("application outcome is required for application status")
        if self.status == "verified" and (
            self.application is None or self.verification is None
            or self.verification.state != "verified"
        ):
            raise ValueError("verified status requires application and verification evidence")
        if self.status == "rolled_back" and self.recovery.state != "rolled_back":
            raise ValueError("rolled_back status requires rolled_back recovery state")

    def to_dict(self) -> dict[str, Any]:
        return {"audit_id": self.audit_id, "finding": self.finding.to_dict(),
                "proposal_id": self.proposal_id,
                "validation": self.validation.to_dict() if self.validation else None,
                "approval": self.approval.to_dict() if self.approval else None,
                "application": self.application.to_dict() if self.application else None,
                "verification": self.verification.to_dict() if self.verification else None,
                "recovery": self.recovery.to_dict(), "status": self.status,
                "recorded_at": self.recorded_at, "metadata": dict(_unfreeze(self.metadata)),
                "read_only": True, "network_accessed": False}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)

    def advance(self, status: AuditStatus, **updates: Any) -> RemediationAuditRecord:
        """Return a new record after a fail-closed, evidence-backed transition."""
        if status not in _STATUSES:
            raise ValueError(f"unsupported audit status: {status}")
        if self.status in _TERMINAL:
            raise ValueError("terminal audit status cannot transition")
        data = {"status": status, **updates}
        return RemediationAuditRecord(**{**self.__dict__, **data}) if hasattr(self, "__dict__") else _replace(self, data)


def _replace(record: RemediationAuditRecord, updates: dict[str, Any]) -> RemediationAuditRecord:
    values = {field: getattr(record, field) for field in (
        "audit_id", "finding", "proposal_id", "validation", "approval", "application",
        "verification", "recovery", "status", "recorded_at", "metadata")}
    values.update(updates)
    return RemediationAuditRecord(**values)


def create_remediation_audit(
    finding: FindingProvenance, proposal: RemediationProposal | str,
    *, audit_id: str | None = None, metadata: dict[str, Any] | None = None,
) -> RemediationAuditRecord:
    """Create a proposed record; all supplied identity is required and preserved."""
    if not isinstance(finding, FindingProvenance):
        raise TypeError("finding must be FindingProvenance")
    proposal_id = proposal.proposal_id if isinstance(proposal, RemediationProposal) else _text(proposal, "proposal_id")
    if isinstance(proposal, RemediationProposal) and proposal.request.subject_id != finding.finding_id:
        raise ValueError("proposal subject_id must match finding_id")
    stable = {"finding": finding.to_dict(), "proposal_id": proposal_id}
    generated = "audit-" + hashlib.sha256(json.dumps(stable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
    return RemediationAuditRecord(_text(audit_id or generated, "audit_id"), finding, proposal_id,
                                  metadata=_freeze(metadata or {}))


def record_validation(record: RemediationAuditRecord, validation: ValidationResult) -> RemediationAuditRecord:
    if validation.status != "valid":
        return _replace(record, {"validation": validation, "status": "uncertain" if validation.status == "uncertain" else "failed"})
    return _replace(record, {"validation": validation, "status": "validated"})


def record_approval(record: RemediationAuditRecord, approval: RemediationApproval) -> RemediationAuditRecord:
    if approval.proposal_id != record.proposal_id:
        raise ValueError("approval proposal_id does not match audit proposal")
    if approval.state != "approved":
        return _replace(record, {"approval": approval, "status": "failed"})
    if record.validation is None or record.validation.status != "valid":
        raise ValueError("approval requires valid recorded validation")
    return _replace(record, {"approval": approval, "status": "approved"})


def record_application(record: RemediationAuditRecord, outcome: ApplicationOutcome) -> RemediationAuditRecord:
    if record.status != "approved":
        raise ValueError("application outcome requires approved audit status")
    return _replace(record, {"application": outcome, "status": outcome.state})


def record_verification(record: RemediationAuditRecord, verification: VerificationResult) -> RemediationAuditRecord:
    if record.status != "applied" or record.application is None or record.application.state != "applied":
        raise ValueError("verification requires an applied application outcome")
    return _replace(record, {"verification": verification, "status": verification.state})


def record_recovery(record: RemediationAuditRecord, recovery: RecoveryState) -> RemediationAuditRecord:
    if recovery.state == "rolled_back":
        return _replace(record, {"recovery": recovery, "status": "rolled_back"})
    return _replace(record, {"recovery": recovery})


build_remediation_audit = create_remediation_audit

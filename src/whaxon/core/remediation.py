"""Deterministic, read-only remediation planning for dependency diagnostics."""
from __future__ import annotations

import hashlib
import json
import platform
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from whaxon.core.dependencies import collect_dependency_report, load_dependency_manifest

PLAN_SCHEMA_VERSION = 1
LIFECYCLE_SCHEMA_VERSION = 1

_LIFECYCLE_STATUSES = {"proposed", "validated", "unsupported", "uncertain", "rejected"}
_APPROVAL_STATES = {"pending", "approved", "rejected", "blocked"}


def _required_text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _optional_text(value: Any, name: str) -> str | None:
    if value is None or value == "":
        return None
    return _required_text(value, name)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True)
class RemediationProvenance:
    """Evidence binding for a remediation request; values are identifiers, not secrets."""

    source_type: str
    source_id: str
    evidence_refs: tuple[str, ...] = ()
    source_digest: str | None = None
    observed_at: str | None = None

    def __post_init__(self) -> None:
        _required_text(self.source_type, "source_type")
        _required_text(self.source_id, "source_id")
        if not isinstance(self.evidence_refs, tuple) or any(
            not isinstance(ref, str) or not ref.strip() for ref in self.evidence_refs
        ):
            raise ValueError("evidence_refs must be a tuple of non-empty strings")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_type": self.source_type,
            "source_id": self.source_id,
            "evidence_refs": list(self.evidence_refs),
            "source_digest": self.source_digest,
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True)
class RemediationRequest:
    """Normalized, review-only intent. It is never an authorization to mutate."""

    request_id: str
    subject_id: str
    remediation_kind: str
    requested_by: str
    provenance: RemediationProvenance
    constraints: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        for value, name in ((self.request_id, "request_id"), (self.subject_id, "subject_id"),
                            (self.remediation_kind, "remediation_kind"),
                            (self.requested_by, "requested_by")):
            _required_text(value, name)
        if not isinstance(self.constraints, dict):
            raise TypeError("constraints must be a mapping")

    def to_dict(self) -> dict[str, Any]:
        return {"request_id": self.request_id, "subject_id": self.subject_id,
                "remediation_kind": self.remediation_kind, "requested_by": self.requested_by,
                "provenance": self.provenance.to_dict(), "constraints": dict(self.constraints),
                "created_at": self.created_at}


@dataclass(frozen=True)
class RemediationDiff:
    """A bounded before/after description. No executable command is represented here."""

    path: str
    before: Any
    after: Any
    operation: str = "replace"

    def __post_init__(self) -> None:
        _required_text(self.path, "path")
        if self.operation not in {"add", "remove", "replace"}:
            raise ValueError("operation must be add, remove, or replace")

    def to_dict(self) -> dict[str, Any]:
        return {"path": self.path, "before": self.before, "after": self.after,
                "operation": self.operation}


@dataclass(frozen=True)
class RollbackMetadata:
    """Metadata needed to plan recovery; it does not perform recovery."""

    strategy: str
    snapshot_ref: str | None = None
    restore_target: str | None = None
    recovery_owner: str | None = None

    def __post_init__(self) -> None:
        _required_text(self.strategy, "strategy")
        for value, name in ((self.snapshot_ref, "snapshot_ref"),
                            (self.restore_target, "restore_target"),
                            (self.recovery_owner, "recovery_owner")):
            if value is not None:
                _required_text(value, name)

    @property
    def available(self) -> bool:
        return bool(self.snapshot_ref and self.restore_target)

    def to_dict(self) -> dict[str, Any]:
        return {"strategy": self.strategy, "snapshot_ref": self.snapshot_ref,
                "restore_target": self.restore_target, "recovery_owner": self.recovery_owner,
                "available": self.available}


@dataclass(frozen=True)
class RemediationProposal:
    request: RemediationRequest
    diffs: tuple[RemediationDiff, ...]
    rollback: RollbackMetadata
    proposal_id: str
    status: str = "proposed"
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in _LIFECYCLE_STATUSES:
            raise ValueError(f"unsupported remediation status: {self.status}")
        if not self.diffs:
            raise ValueError("a remediation proposal requires at least one diff")

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": LIFECYCLE_SCHEMA_VERSION, "proposal_id": self.proposal_id,
                "request": self.request.to_dict(), "diffs": [d.to_dict() for d in self.diffs],
                "rollback": self.rollback.to_dict(), "status": self.status,
                "warnings": list(self.warnings), "review_only": True,
                "execution_authorized": False}


@dataclass(frozen=True)
class ValidationResult:
    status: str
    checks: tuple[str, ...] = ()
    reason: str = ""
    validated_at: str = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if self.status not in {"valid", "invalid", "unsupported", "uncertain"}:
            raise ValueError("validation status must be valid, invalid, unsupported, or uncertain")
        if self.status != "valid" and not self.reason.strip():
            raise ValueError("non-valid validation results require a reason")

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "checks": list(self.checks), "reason": self.reason,
                "validated_at": self.validated_at}


@dataclass(frozen=True)
class RemediationApproval:
    proposal_id: str
    state: str = "pending"
    approved_by: str | None = None
    decided_at: str | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        _required_text(self.proposal_id, "proposal_id")
        if self.state not in _APPROVAL_STATES:
            raise ValueError(f"unsupported approval state: {self.state}")
        if self.state == "approved" and not self.approved_by:
            raise ValueError("approved state requires approved_by")

    def to_dict(self) -> dict[str, Any]:
        return {"proposal_id": self.proposal_id, "state": self.state,
                "approved_by": self.approved_by, "decided_at": self.decided_at,
                "reason": self.reason}


def normalize_remediation_request(value: RemediationRequest | dict[str, Any]) -> RemediationRequest:
    """Normalize a request and fail closed on missing identity or provenance."""
    if isinstance(value, RemediationRequest):
        return value
    if not isinstance(value, dict):
        raise TypeError("remediation request must be a mapping or RemediationRequest")
    raw = value.get("provenance")
    if not isinstance(raw, dict):
        raise ValueError("provenance is required")
    provenance = RemediationProvenance(
        source_type=_required_text(raw.get("source_type"), "provenance.source_type"),
        source_id=_required_text(raw.get("source_id"), "provenance.source_id"),
        evidence_refs=tuple(raw.get("evidence_refs", ())),
        source_digest=_optional_text(raw.get("source_digest"), "provenance.source_digest"),
        observed_at=_optional_text(raw.get("observed_at"), "provenance.observed_at"),
    )
    return RemediationRequest(
        request_id=_required_text(value.get("request_id"), "request_id"),
        subject_id=_required_text(value.get("subject_id"), "subject_id"),
        remediation_kind=_required_text(value.get("remediation_kind"), "remediation_kind"),
        requested_by=_required_text(value.get("requested_by"), "requested_by"),
        provenance=provenance,
        constraints=dict(value.get("constraints") or {}),
        created_at=value.get("created_at") or _utc_now(),
    )


def build_remediation_proposal(
    request: RemediationRequest | dict[str, Any],
    diffs: list[RemediationDiff] | tuple[RemediationDiff, ...],
    rollback: RollbackMetadata,
    *,
    warnings: tuple[str, ...] = (),
) -> RemediationProposal:
    """Create a deterministic proposal; this function never applies a diff."""
    normalized = normalize_remediation_request(request)
    normalized_diffs = tuple(diffs)
    if any(not isinstance(diff, RemediationDiff) for diff in normalized_diffs):
        raise TypeError("diffs must contain RemediationDiff values")
    if not isinstance(rollback, RollbackMetadata):
        raise TypeError("rollback must be RollbackMetadata")
    request_basis = normalized.to_dict()
    request_basis.pop("created_at", None)
    basis = {"request": request_basis, "diffs": [d.to_dict() for d in normalized_diffs],
             "rollback": rollback.to_dict()}
    proposal_id = "rem-" + hashlib.sha256(
        json.dumps(basis, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]
    return RemediationProposal(normalized, normalized_diffs, rollback, proposal_id,
                               warnings=tuple(warnings))


def validate_remediation_proposal(
    proposal: RemediationProposal, *, supported_kinds: set[str] | frozenset[str] | None = None,
    validator: Any = None,
) -> ValidationResult:
    """Validate structure and optional policy without dispatching or mutating state."""
    if not isinstance(proposal, RemediationProposal):
        raise TypeError("proposal must be a RemediationProposal")
    if supported_kinds is not None and proposal.request.remediation_kind not in supported_kinds:
        return ValidationResult("unsupported", reason="remediation kind is not admitted")
    if not proposal.rollback.available:
        return ValidationResult("unsupported", reason="rollback metadata is incomplete")
    if validator is not None:
        try:
            outcome = validator(proposal)
        except Exception as exc:  # policy/plugin failure is never approval
            return ValidationResult("uncertain", reason=f"validator failure: {exc}")
        if outcome is not True:
            return ValidationResult("uncertain", reason="validator did not produce a definitive approval")
    return ValidationResult("valid", checks=("identity", "provenance", "diff", "rollback"))


def decide_remediation(
    proposal: RemediationProposal, validation: ValidationResult, *, approver: str,
    approve: bool = True, reason: str = "", decided_at: str | None = None,
) -> RemediationApproval:
    """Record an explicit human decision; unsupported/uncertain validation blocks approval."""
    _required_text(approver, "approver")
    if not isinstance(validation, ValidationResult):
        raise TypeError("validation must be a ValidationResult")
    if not isinstance(proposal, RemediationProposal):
        raise TypeError("proposal must be a RemediationProposal")
    if approve and validation.status != "valid":
        return RemediationApproval(proposal.proposal_id, "blocked", reason=validation.reason)
    return RemediationApproval(
        proposal.proposal_id, "approved" if approve else "rejected", approver,
        decided_at or _utc_now(), reason or ("approved" if approve else "rejected"),
    )


def build_python_package_argv(entry: dict[str, Any]) -> list[str]:
    """Return the exact fixed pip argument vector shown in plans and executed."""
    requirement = f"{entry['id']}>={entry['minimum_version']}"
    return [
        sys.executable, "-m", "pip", "--isolated", "install",
        "--disable-pip-version-check", "--no-input", "--quiet",
        "--progress-bar", "off", "--only-binary=:all:",
        "--index-url", "https://pypi.org/simple", requirement,
    ]


def _python_package_option(
    entry: dict[str, Any], *, automatic_installation_enabled: bool
) -> dict[str, Any]:
    requirement = f"{entry['id']}>={entry['minimum_version']}"
    description = f"Install or upgrade {entry['id']} in the active interpreter."
    argv = build_python_package_argv(entry)
    return {
        "id": f"pip:{entry['id']}",
        "kind": "python-package",
        "title": description,
        "command": argv,
        "display_command": (
            subprocess.list2cmdline(argv)
            if platform.system() == "Windows"
            else shlex.join(argv)
        ),
        "package_source": "https://pypi.org/simple",
        "package_specifier": requirement,
        "may_install_transitive_dependencies": True,
        "requires_network": True,
        "requires_privilege": False,
        "system_wide": False,
        "requires_virtual_environment": True,
        "automated_execution_supported": automatic_installation_enabled,
        "approval_required": True,
        "warning": "Preview only. This plan does not execute pip or resolve/install packages. After approval, pip may install or update transitive dependencies from the configured PyPI index; binary wheels only, no source builds.",
    }


def build_remediation_plan(*, dependency_ids: list[str] | None = None,
                           data_dir: Path | None = None) -> dict[str, Any]:
    """Build a deterministic plan from the packaged manifest and current read-only state."""
    manifest = load_dependency_manifest()
    report = collect_dependency_report(data_dir=data_dir)
    entries = {entry["id"]: entry for entry in manifest["dependencies"]}
    policy = manifest.get("policy", {})
    automatic_installation_enabled = (
        policy.get("automatic_installation_enabled") is True
        and "python-package" in policy.get("automatic_installation_kinds", [])
    )
    observed = {entry["id"]: entry for entry in report["dependencies"]}
    selected = set(observed) if dependency_ids is None else set(dependency_ids)
    unknown = sorted(selected - set(observed))
    actions: list[dict[str, Any]] = []
    for dep_id in sorted(selected & set(observed)):
        result = observed[dep_id]
        if result["status"] in {"READY", "DETECTED"}:
            continue
        manifest_entry = entries.get(dep_id)
        if manifest_entry and manifest_entry.get("kind") == "python-package":
            actions.append({
                "dependency_id": dep_id,
                "current_status": result["status"],
                "options": [_python_package_option(
                    manifest_entry,
                    automatic_installation_enabled=automatic_installation_enabled,
                )],
            })
        elif dep_id == "python":
            actions.append({
                "dependency_id": dep_id,
                "current_status": result["status"],
                "options": [{
                    "id": "manual:python-runtime",
                    "kind": "manual",
                    "title": "Install a supported Python 3.11+ runtime using the official distribution for this operating system.",
                    "command": None,
                    "display_command": None,
                    "requires_network": None,
                    "requires_privilege": "depends-on-install-method",
                    "system_wide": "depends-on-install-method",
                    "automated_execution_supported": False,
                    "approval_required": False,
                    "warning": "WHAXON cannot safely choose a Python installer for this host yet.",
                }],
            })
        else:
            actions.append({
                "dependency_id": dep_id,
                "current_status": result["status"],
                "options": [{
                    "id": f"manual:{dep_id}",
                    "kind": "manual",
                    "title": result.get("remediation") or "Consult the official project installation instructions.",
                    "command": None,
                    "display_command": None,
                    "requires_network": None,
                    "requires_privilege": "unknown",
                    "system_wide": "unknown",
                    "automated_execution_supported": False,
                    "approval_required": False,
                    "warning": "No trusted platform-specific installer is configured for this dependency.",
                }],
            })
    plan_basis = {
        "selected": sorted(selected),
        "environment": report["environment"],
        "manifest": manifest,
        "actions": actions,
    }
    plan_id = "plan-" + hashlib.sha256(
        json.dumps(plan_basis, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]
    return {
        "schema_version": PLAN_SCHEMA_VERSION,
        "plan_id": plan_id,
        "platform": {
            "system": platform.system(),
            "machine": platform.machine(),
        },
        "overall_status": report["overall_status"],
        "actions": actions,
        "unknown_dependency_ids": unknown,
        "safety": {
            "read_only": True,
            "commands_executed": False,
            "network_accessed": False,
            "installation_attempted": False,
            "privilege_escalation_attempted": False,
            "approval_granted": False,
        },
        "notice": "A plan is not authorization. No command in this document has been executed.",
    }

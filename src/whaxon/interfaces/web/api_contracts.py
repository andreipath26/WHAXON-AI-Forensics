"""Typed internal contracts for the existing HTTP API.

These models validate values at the Flask boundary without defining routes or
changing the public request and response representation. Request variants model
the existing JSON bodies, including their strict fields and defaults; response
models preserve selected existing serialized shapes.
"""
from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WorkflowRunRequest(BaseModel):
    """Execution limits accepted by the existing workflow-run endpoint."""

    model_config = ConfigDict(strict=True, extra="ignore")

    max_tasks: int = Field(default=100, ge=1, le=1000)
    max_attempts: int = Field(default=2, ge=1, le=1000)
    max_concurrency: int = Field(default=4, ge=1, le=1000)


class WorkflowToolProposalRequest(BaseModel):
    """Fixed catalog-tool proposal accepted by the existing V2 route."""

    model_config = ConfigDict(strict=True, extra="forbid")

    kind: Literal["tool"]
    mission_id: str
    id: str
    tool: str
    target: str
    save: bool = False


class WorkflowFindingProposalRequest(BaseModel):
    """Sealed-finding verification or retest proposal request."""

    model_config = ConfigDict(strict=True, extra="forbid")

    kind: Literal["verification"]
    mission_id: str
    id: str
    source_job_id: str
    finding_seq: int = Field(ge=0)
    mode: str
    save: bool = False


class AIWorkflowProposalRequest(BaseModel):
    """Typed planning input accepted by the existing AI proposal route."""

    model_config = ConfigDict(strict=True, extra="ignore")

    mission_id: str = Field(min_length=1)
    id: str = Field(min_length=1)
    goal: str = Field(min_length=1, max_length=10_000)
    target: str = Field(min_length=1, max_length=2_048)
    history: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    step: int = Field(default=1, ge=1, le=33)
    save: bool = False

    @field_validator("history")
    @classmethod
    def bound_history_item_size(cls, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Reject oversized serialized history items before provider invocation."""
        for item in history:
            try:
                encoded = json.dumps(item, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError):
                # Preserve Core's existing error handling for non-JSON values.
                continue
            if len(encoded) > 4_096:
                raise ValueError("AI proposal history exceeds allowed limits")
        return history


class ExecutionLimitsRequest(BaseModel):
    """Tightening-only mission or workflow attempt/concurrency limits."""

    model_config = ConfigDict(strict=True, extra="ignore")

    max_total_attempts: int = Field(ge=1)
    max_concurrency: int = Field(ge=1)


class MissionRuntimeLimitRequest(BaseModel):
    """Finite positive cumulative mission attempt wall-time cap."""

    model_config = ConfigDict(strict=True, extra="ignore")

    max_runtime_s: float = Field(gt=0, allow_inf_nan=False)


class RateLimitRequest(BaseModel):
    """Positive finite dispatch spacing accepted by existing rate-limit routes."""

    model_config = ConfigDict(strict=True, extra="ignore")

    min_spacing_s: float = Field(gt=0, allow_inf_nan=False)


class DeadlineRequest(BaseModel):
    """Positive finite Unix timestamp accepted by existing deadline routes."""

    model_config = ConfigDict(strict=True, extra="ignore")

    deadline_at: float = Field(gt=0, allow_inf_nan=False)


class MissionCostLimitRequest(BaseModel):
    """Nonnegative integer USD-micro cap accepted by the mission cost route."""

    model_config = ConfigDict(strict=True, extra="ignore")

    max_cost_microusd: int = Field(ge=0)


class WorkflowApprovalGrantRequest(BaseModel):
    """Operator consent input accepted by the existing approval route."""

    model_config = ConfigDict(strict=True, extra="ignore")

    task_key: str
    approval_id: str
    expires_at: float = Field(allow_inf_nan=False)


class WorkflowAttemptReconciliationRequest(BaseModel):
    """Manual reconciliation evidence for one uncertain provider attempt."""

    model_config = ConfigDict(strict=True, extra="ignore")

    attempt_id: str
    disposition: str
    evidence_ref: str
    note: str


class WorkflowProviderResultRecoveryRequest(BaseModel):
    """Opt-in recovery from an exact durable provider job, with no caller result."""

    model_config = ConfigDict(strict=True, extra="forbid")

    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    recover_provider_result: Literal[True]


class WorkflowPlanReconciliationRequest(BaseModel):
    """Lease timeout used when reconciling stale workflow attempts."""

    model_config = ConfigDict(strict=True, extra="ignore")

    stale_after_s: float = Field(default=60.0, allow_inf_nan=False)


class WorkflowMissionCreateRequest(BaseModel):
    """Mission identity, objective, and optional mode accepted by the V2 route."""

    model_config = ConfigDict(strict=True, extra="ignore")

    id: str
    objective: str
    operation_mode: str | None = None


class OperationModeUpdateRequest(BaseModel):
    """Global human-in-the-loop operation mode update request."""

    model_config = ConfigDict(strict=True, extra="forbid")

    mode: Literal["manual", "assisted", "supervised"]


class MissionOperationModeUpdateRequest(BaseModel):
    """Per-mission operation mode override (or inherit/null to clear)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    mode: Literal["manual", "assisted", "supervised", "inherit"] | None = None


class SupervisedAISessionStartRequest(BaseModel):
    """Start an iterative human-in-the-loop supervised AI session on a mission."""

    model_config = ConfigDict(strict=True, extra="forbid")

    goal: str = Field(min_length=1, max_length=10_000)
    target: str = Field(min_length=1, max_length=2_048)
    max_steps: int = Field(default=6, ge=1, le=12)
    plan_id: str | None = None


class SupervisedAISessionAdvanceRequest(BaseModel):
    """Advance a supervised AI session to draft the next bounded V2 step."""

    model_config = ConfigDict(strict=True, extra="forbid")

    plan_id: str | None = None
    approve_phase: Literal["recon", "enumeration", "vulnerability"] | None = None


class SupervisedAISessionStopRequest(BaseModel):
    """Stop an active supervised AI session without affecting approved plans."""

    model_config = ConfigDict(strict=True, extra="forbid")

    reason: str = Field(default="stopped by operator", max_length=500)


class WorkflowPlanCreateRequest(BaseModel):
    """Persisted plan request accepted by the existing V2 route."""

    model_config = ConfigDict(strict=True, extra="ignore")

    id: str
    plan: dict[str, Any]


class WorkflowFollowupsRequest(BaseModel):
    """Bounded evidence-derived follow-up proposal controls."""

    model_config = ConfigDict(strict=True, extra="forbid")

    max_tasks: int = Field(default=16, ge=1, le=100)
    save: bool = False


class WorkflowAuditVerifyRequest(BaseModel):
    """Caller-held digest compared with a persisted workflow audit snapshot."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_digest: str


class WorkflowRunAccepted(BaseModel):
    """The unchanged 202 response returned by the workflow-run endpoint."""

    model_config = ConfigDict(strict=True, extra="forbid")

    plan_id: str
    run_request_id: str
    request_status: str
    execution_submitted: bool
    execution_completed: bool
    durable_progress_url: str
    run_request_url: str
    run_snapshot_url: str
    deduplicated: bool = False


class WorkflowEventAcknowledgement(BaseModel):
    """The existing durable-event acknowledgement request shape."""

    model_config = ConfigDict(strict=True, extra="ignore")

    consumer: str
    event_id: int


class WorkflowEventAcknowledgementResult(BaseModel):
    """The unchanged event acknowledgement response shape."""

    model_config = ConfigDict(strict=True, extra="forbid")

    plan_id: str
    consumer_id: str
    last_event_id: int


class EvidenceRecord(BaseModel):
    """One persisted record returned by the job evidence inspector.

    The legacy evidence routes predate the typed V2 contracts and return rows
    directly from SQLite.  Keeping this response model here gives every
    consumer one explicit, bounded shape without changing that wire format.
    """

    model_config = ConfigDict(strict=True, extra="forbid")

    seq: int = Field(ge=0)
    kind: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    path: str | None = None
    note: str | None = Field(default=None, max_length=10_000)
    added_at: float = Field(ge=0, allow_inf_nan=False)

    @field_validator("name", "kind", "note")
    @classmethod
    def reject_nul_text(cls, value: str | None) -> str | None:
        if value is not None and "\x00" in value:
            raise ValueError("evidence text must not contain NUL bytes")
        return value

    @field_validator("path")
    @classmethod
    def require_safe_relative_path(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        if "\x00" in value or "\\" in value:
            raise ValueError("evidence path must be a relative POSIX path")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "." in path.parts:
            raise ValueError("evidence path must remain within the data directory")
        return value


class EvidenceUploadResponse(BaseModel):
    """The stable response returned after a note or file is recorded."""

    model_config = ConfigDict(strict=True, extra="forbid")

    seq: int = Field(ge=0)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class EvidenceDeleteResponse(BaseModel):
    """The stable response returned after an evidence record is removed."""

    model_config = ConfigDict(strict=True, extra="forbid")

    ok: bool


def validate_evidence_records(payload: Any) -> list[EvidenceRecord]:
    """Validate a job evidence collection with an index-aware error.

    This helper is intentionally side-effect free so API handlers, CLI/UI
    adapters, and tests can apply the same response contract independently.
    """

    if not isinstance(payload, list):
        raise ValueError("evidence response must be a JSON array")
    records: list[EvidenceRecord] = []
    seen: set[int] = set()
    for index, item in enumerate(payload):
        try:
            record = EvidenceRecord.model_validate(item)
        except Exception as exc:
            raise ValueError(f"invalid evidence record at index {index}: {exc}") from exc
        if record.seq in seen:
            raise ValueError(f"duplicate evidence sequence at index {index}: {record.seq}")
        seen.add(record.seq)
        records.append(record)
    return records

"""P1 regression coverage for review, retest, lifecycle, and report boundaries."""
from __future__ import annotations

import pytest

from whaxon.core.finding_lifecycle import FindingLifecycleHistory
from whaxon.core.finding_review import FindingReviewError, FindingReviewWorkflow
from whaxon.core.report_readiness import evaluate_report_readiness
from whaxon.core.retest_history import (
    EvidenceQualityError,
    RetestHistoryLedger,
    validate_evidence_quality,
)


def test_review_workflow_rejects_illegal_transition_and_supports_explicit_reopen():
    workflow = FindingReviewWorkflow()
    workflow.transition(
        "finding-1", status="accepted_risk", reviewer="alice", reason="risk accepted",
    )
    with pytest.raises(FindingReviewError, match="invalid review transition"):
        workflow.transition(
            "finding-1", status="accepted_for_retest", reviewer="alice", reason="retry",
        )

    reopened = workflow.transition(
        "finding-1", status="triaged", reviewer="alice", reason="new evidence",
    )
    assert reopened.status == "triaged"


def test_retest_history_rejects_duplicate_attempt_and_malformed_evidence():
    ledger = RetestHistoryLedger()
    kwargs = {
        "attempt_id": "attempt-1",
        "finding_id": "finding-1",
        "outcome": "fixed",
        "reason": "patch verified",
        "evidence_ref": "evidence-1",
    }
    ledger.record(**kwargs)
    with pytest.raises(ValueError, match="duplicate retest attempt_id"):
        ledger.record(**kwargs)
    with pytest.raises(EvidenceQualityError, match="non-empty strings"):
        validate_evidence_quality(
            evidence_refs=("",), has_request_context=True, has_observation_marker=True,
        )


def test_lifecycle_and_readiness_reject_malformed_audit_inputs():
    lifecycle = FindingLifecycleHistory()
    with pytest.raises(ValueError, match="actor and reason must be strings"):
        lifecycle.transition("finding-1", to_state="verified", actor=None, reason="confirmed")
    with pytest.raises(ValueError, match="non-negative integer"):
        evaluate_report_readiness(
            unresolved_uncertain_attempts=-1,
            missing_evidence_refs=[],
            coverage_omissions_disclosed=True,
        )


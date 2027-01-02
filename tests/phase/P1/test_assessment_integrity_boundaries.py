"""P1 regression coverage for review, retest, lifecycle, and report boundaries."""
from __future__ import annotations

import hmac
import sqlite3

import pytest

from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.assessment_store import AssessmentStore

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



def test_assessment_record_persistence_rejects_untrusted_identity_values(tmp_path):
    store = AssessmentStore(_AssessmentJobStore(tmp_path / "assessment.db"))
    store.create_organization(Organization("org-1", "Org"), "owner")
    store.create_assessment(Assessment("assessment-1", "org-1", "Assessment"), "owner")

    with pytest.raises(ValueError, match="record id"):
        store.add_assessment_record(
            "assessment-1", "owner", record_id=" bad", record_type="finding",
            label="Finding",
        )
    with pytest.raises(ValueError, match="record label"):
        store.add_assessment_record(
            "assessment-1", "owner", record_id="finding-1", record_type="finding",
            label="\n",
        )
    with pytest.raises(ValueError, match="supersedes id"):
        store.add_assessment_record(
            "assessment-1", "owner", record_id="finding-1", record_type="finding",
            label="Finding", supersedes_id="\t",
        )

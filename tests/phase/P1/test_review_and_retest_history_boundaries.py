"""P1 regression coverage for append-only review/retest history boundaries."""
from __future__ import annotations

import pytest

from whaxon.core.finding_review import FindingReviewError, FindingReviewWorkflow
from whaxon.core.retest_history import RetestHistoryLedger


def test_review_workflow_preserves_audit_history_across_reopen():
    workflow = FindingReviewWorkflow()
    workflow.transition(
        " finding-1 ", status="accepted_risk", reviewer="alice", reason="risk accepted",
    )
    workflow.transition(
        "finding-1", status="triaged", reviewer="bob", reason="new evidence",
    )

    history = workflow.history_for(" finding-1 ")
    assert [entry.status for entry in history] == ["accepted_risk", "triaged"]
    assert [entry.reviewer for entry in history] == ["alice", "bob"]
    assert workflow.current_status("finding-1") == "triaged"


def test_review_history_rejects_empty_identity():
    with pytest.raises(FindingReviewError, match="finding_id is required"):
        FindingReviewWorkflow().history_for(" ")


def test_retest_history_normalizes_lookup_identity_and_rejects_empty_identity():
    ledger = RetestHistoryLedger()
    ledger.record(
        attempt_id="attempt-1",
        finding_id="finding-1",
        outcome="fixed",
        reason="patch verified",
        evidence_ref="evidence-1",
    )

    assert len(ledger.history_for(" finding-1 ")) == 1
    with pytest.raises(ValueError, match="finding_id is required"):
        ledger.history_for(" ")


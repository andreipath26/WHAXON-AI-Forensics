"""Tests for Batch 10 items 17-20: finding reasoning, review, grouping, evidence quality, retest history."""
from __future__ import annotations

import pytest

from whaxon.core.finding_grouping import group_findings
from whaxon.core.finding_reasoning import build_finding_reasoning
from whaxon.core.finding_review import FindingReviewError, FindingReviewWorkflow
from whaxon.core.findings import Finding
from whaxon.core.retest_history import (
    EvidenceQualityError,
    RetestHistoryLedger,
    validate_evidence_quality,
)


def test_finding_reasoning_review_grouping_and_retest_history() -> None:
    f1 = Finding(kind="sqli", severity="high", source="sqlmap", cwe="CWE-89", data={"host": "api.test"})
    f2 = Finding(kind="xss", severity="medium", source="dalfox", cwe="CWE-79", data={"host": "web.test"})

    reasoning = build_finding_reasoning(f1, markers=("sql_syntax_error",), verified_by_deterministic_check=True)
    assert "CWE-89" in reasoning.knowledge_refs
    assert reasoning.verified_by_deterministic_check is True

    wf = FindingReviewWorkflow()
    rev = wf.transition("f-1", status="accepted_for_retest", reviewer="alice", reason="Patch deployed")
    assert rev.status == "accepted_for_retest"
    with pytest.raises(FindingReviewError, match="invalid review status"):
        wf.transition("f-1", status="auto_fixed", reviewer="alice", reason="nope")

    grouped = group_findings([f1, f2], by="severity")
    assert list(grouped.keys()) == ["high", "medium"]

    qual = validate_evidence_quality(evidence_refs=("ev-1",), has_request_context=True, has_observation_marker=True)
    assert qual["replayable_request_context"] is True
    with pytest.raises(EvidenceQualityError, match="observation marker"):
        validate_evidence_quality(evidence_refs=("ev-1",), has_request_context=True, has_observation_marker=False)

    retests = RetestHistoryLedger()
    retests.record(attempt_id="r-1", finding_id="f-1", outcome="fixed", reason="Parameterized query verified", evidence_ref="ev-2")
    assert retests.history_for("f-1")[0].outcome == "fixed"

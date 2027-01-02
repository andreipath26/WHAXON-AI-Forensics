"""P1 S9 durable lifecycle/retest/report-readiness regression coverage."""
from __future__ import annotations

import copy

import pytest

from whaxon.core.finding_lifecycle import FindingLifecycleHistory
from whaxon.core.report_readiness import evaluate_report_readiness
from whaxon.core.retest_history import RetestHistoryLedger


def test_retest_history_round_trips_and_rejects_duplicate_attempts():
    ledger = RetestHistoryLedger()
    ledger.record(
        attempt_id="attempt-1", finding_id="finding-1", outcome="fixed",
        reason="patch verified", evidence_ref="ev-1", state_before="confirmed",
        state_after="fixed",
    )
    snapshot = ledger.to_dict()
    restored = RetestHistoryLedger.from_dict(snapshot)
    assert restored.history_for("finding-1") == ledger.history_for("finding-1")
    tampered = copy.deepcopy(snapshot)
    tampered["attempts"].append(tampered["attempts"][0])
    with pytest.raises(ValueError, match="duplicate retest attempt_id"):
        RetestHistoryLedger.from_dict(tampered)


def test_retest_history_rejects_invalid_timestamp_and_state_pair():
    payload = {
        "schema_version": "whaxon.retest-history.v1",
        "attempts": [{
            "attempt_id": "a", "finding_id": "f", "outcome": "fixed",
            "reason": "verified", "evidence_ref": "ev", "recorded_at": True,
            "state_before": "confirmed", "state_after": "fixed",
        }],
    }
    with pytest.raises(ValueError, match="recorded_at must be numeric"):
        RetestHistoryLedger.from_dict(payload)


def test_lifecycle_history_round_trips_and_rejects_discontinuity():
    history = FindingLifecycleHistory()
    history.transition("f-1", to_state="verified", actor="alice", reason="evidence")
    history.transition("f-1", to_state="retest_pending", actor="alice", reason="retest")
    restored = FindingLifecycleHistory.from_dict(history.to_dict())
    assert [e.to_state for e in restored.history_for("f-1")] == ["verified", "retest_pending"]
    bad = history.to_dict()
    bad["events"][1]["from_state"] = "candidate"
    with pytest.raises(ValueError, match="discontinuous"):
        FindingLifecycleHistory.from_dict(bad)


def test_report_readiness_returns_explicit_blockers_and_ready_state():
    blocked = evaluate_report_readiness(
        unresolved_uncertain_attempts=1,
        missing_evidence_refs=["ev-2"],
        coverage_omissions_disclosed=False,
    )
    assert blocked["ready"] is False
    assert len(blocked["blockers"]) == 3
    ready = evaluate_report_readiness(
        unresolved_uncertain_attempts=0,
        missing_evidence_refs=[],
        coverage_omissions_disclosed=True,
    )
    assert ready == {"ready": True, "status": "ready", "blockers": []}

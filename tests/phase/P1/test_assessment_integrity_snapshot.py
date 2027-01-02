from __future__ import annotations

import copy

import pytest

from whaxon.core.assessment_integrity import AssessmentIntegrity
from whaxon.core.coverage_ledger import CoverageEntry
from whaxon.core.findings import Finding


def _finding() -> Finding:
    return Finding(
        kind="vulnerability",
        severity="high",
        source="nuclei",
        data={"template": "CVE-2027-0001", "url": "https://target.example.test"},
    )


def test_assessment_integrity_snapshot_round_trip_preserves_all_components() -> None:
    state = AssessmentIntegrity()
    finding = _finding()
    state.ingest_findings([finding])
    state.record_coverage(
        CoverageEntry(
            asset_id="asset-1",
            capability_id="cap-1",
            outcome="tested_negative",
            evidence_ref="evidence-1",
        )
    )
    state.reviews.transition(
        "finding-1",
        status="triaged",
        reviewer="operator",
        reason="validated candidate",
    )
    state.record_retest(
        attempt_id="attempt-1",
        finding_id="finding-1",
        outcome="still_vulnerable",
        reason="reproduced",
        evidence_ref="evidence-1",
    )

    restored = AssessmentIntegrity.from_dict(state.to_dict())

    assert restored.dedup.snapshot().total_seen == 1
    assert restored.coverage.completeness_summary()["executed"] == 1
    assert restored.reviews.current_status("finding-1") == "triaged"
    assert restored.retests.history_for("finding-1")[0].attempt_id == "attempt-1"


def test_assessment_integrity_snapshot_rejects_component_tampering() -> None:
    state = AssessmentIntegrity()
    state.reviews.transition(
        "finding-1",
        status="triaged",
        reviewer="operator",
        reason="validated candidate",
    )
    payload = copy.deepcopy(state.to_dict())
    payload["reviews"]["history"]["finding-1"][0]["status"] = "accepted_risk"

    with pytest.raises(ValueError, match="assessment integrity snapshot is malformed"):
        AssessmentIntegrity.from_dict(payload)


def test_assessment_integrity_snapshot_rejects_missing_component() -> None:
    state = AssessmentIntegrity()
    payload = state.to_dict()
    del payload["coverage"]

    with pytest.raises(ValueError, match="components are incomplete"):
        AssessmentIntegrity.from_dict(payload)

from __future__ import annotations

import pytest

from whaxon.core.assessment_integrity import AssessmentIntegrity
from whaxon.core.coverage_ledger import CoverageEntry
from whaxon.core.findings import Finding
from whaxon.core.retest_history import EvidenceQualityError


def _finding(source: str, severity: str = "low") -> Finding:
    return Finding(
        kind="xss",
        severity=severity,
        source=source,
        title="Reflected XSS",
        data={"host": "example.test", "parameter": "q"},
    )


def test_assessment_integrity_dedupes_groups_and_tracks_coverage() -> None:
    integrity = AssessmentIntegrity()
    result = integrity.ingest_findings([_finding("a"), _finding("b", "high")])
    assert result.total_seen == 2
    assert result.duplicate_count == 1
    assert result.unique_findings[0].severity == "high"
    assert integrity.group(result.unique_findings, by="kind")["xss"]
    integrity.record_coverage(CoverageEntry("asset-1", "xss", "tested_negative", "ev-1"))
    assert integrity.coverage_summary()["completeness_ratio"] == 1.0


def test_assessment_integrity_blocks_unqualified_retest_and_report() -> None:
    integrity = AssessmentIntegrity()
    with pytest.raises(EvidenceQualityError):
        integrity.validate_retest_evidence(
            evidence_refs=(), has_request_context=False, has_observation_marker=False
        )
    blocked = integrity.readiness(
        unresolved_uncertain_attempts=1,
        missing_evidence_refs=["ev-missing"],
        coverage_omissions_disclosed=False,
    )
    assert blocked["ready"] is False
    assert len(blocked["blockers"]) == 3

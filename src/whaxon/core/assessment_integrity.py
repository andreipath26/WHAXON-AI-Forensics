"""Integrated findings, coverage, retest, and report-readiness governance."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .coverage_ledger import CoverageEntry, CoverageLedger
from .finding_dedup import DeduplicationResult, FindingDeduplicationPool
from .finding_grouping import group_findings
from .finding_reasoning import FindingReasoningRecord, build_finding_reasoning
from .finding_review import FindingReviewWorkflow
from .findings import Finding
from .report_readiness import evaluate_report_readiness
from .retest_history import RetestHistoryLedger, validate_evidence_quality


class AssessmentIntegrity:
    """Single deterministic composition point for assessment truthfulness."""

    def __init__(self) -> None:
        self.dedup = FindingDeduplicationPool()
        self.coverage = CoverageLedger()
        self.reviews = FindingReviewWorkflow()
        self.retests = RetestHistoryLedger()

    def ingest_findings(self, findings: Sequence[Finding]) -> DeduplicationResult:
        return self.dedup.add_many(findings)

    def group(self, findings: Sequence[Finding], *, by: str = "severity") -> dict[str, list[Finding]]:
        return group_findings(findings, by=by)

    def reason(
        self,
        finding: Finding,
        *,
        markers: tuple[str, ...],
        verified: bool,
    ) -> FindingReasoningRecord:
        return build_finding_reasoning(
            finding,
            markers=markers,
            verified_by_deterministic_check=verified,
        )

    def record_coverage(self, entry: CoverageEntry) -> None:
        self.coverage.record(entry)

    def coverage_summary(self) -> dict[str, Any]:
        return self.coverage.completeness_summary()

    def validate_retest_evidence(
        self,
        *,
        evidence_refs: tuple[str, ...],
        has_request_context: bool,
        has_observation_marker: bool,
    ) -> dict[str, bool]:
        return validate_evidence_quality(
            evidence_refs=evidence_refs,
            has_request_context=has_request_context,
            has_observation_marker=has_observation_marker,
        )

    def record_retest(self, **kwargs: Any):
        return self.retests.record(**kwargs)

    def readiness(
        self,
        *,
        unresolved_uncertain_attempts: int,
        missing_evidence_refs: list[str],
        coverage_omissions_disclosed: bool,
    ) -> dict[str, object]:
        return evaluate_report_readiness(
            unresolved_uncertain_attempts=unresolved_uncertain_attempts,
            missing_evidence_refs=missing_evidence_refs,
            coverage_omissions_disclosed=coverage_omissions_disclosed,
        )

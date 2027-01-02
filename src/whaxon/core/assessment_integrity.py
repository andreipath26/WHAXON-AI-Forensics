"""Integrated findings, coverage, retest, and report-readiness governance."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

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

    def to_dict(self) -> dict[str, object]:
        """Return one versioned snapshot for restart-safe assessment governance."""
        return {
            "schema_version": "whaxon.assessment-integrity.v1",
            "dedup": self.dedup.to_dict(),
            "coverage": self.coverage.to_dict(),
            "reviews": self.reviews.to_dict(),
            "retests": self.retests.to_dict(),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object]) -> AssessmentIntegrity:
        """Restore all S8/S9 governance components atomically and fail closed."""
        if not isinstance(payload, Mapping):
            raise ValueError("assessment integrity snapshot must be an object")
        if payload.get("schema_version") != "whaxon.assessment-integrity.v1":
            raise ValueError("unsupported assessment integrity schema version")
        expected = {"schema_version", "dedup", "coverage", "reviews", "retests"}
        unknown = set(payload) - expected
        if unknown or any(key not in payload for key in expected - {"schema_version"}):
            raise ValueError("assessment integrity snapshot components are incomplete")
        try:
            dedup = FindingDeduplicationPool.from_dict(
                cast(Mapping[str, Any], payload["dedup"])
            )
            coverage = CoverageLedger.from_dict(
                cast(Mapping[str, Any], payload["coverage"])
            )
            reviews = FindingReviewWorkflow.from_dict(
                cast(Mapping[str, object], payload["reviews"])
            )
            retests = RetestHistoryLedger.from_dict(
                cast(Mapping[str, Any], payload["retests"])
            )
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError("assessment integrity snapshot is malformed") from exc
        restored = cls()
        restored.dedup = dedup
        restored.coverage = coverage
        restored.reviews = reviews
        restored.retests = retests
        return restored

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

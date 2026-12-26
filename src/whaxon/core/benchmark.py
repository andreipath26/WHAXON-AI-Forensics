"""Ground-truth benchmark fixtures (A276) and regression benchmark reporting (A281)."""
from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from .finding_dedup import deduplicate_findings, finding_fingerprint
from .findings import Finding

BENCHMARK_SCHEMA_VERSION = "whaxon.benchmark.v1"


@dataclass(frozen=True)
class BenchmarkFixture:
    fixture_id: str
    description: str
    expected_findings: tuple[Finding, ...]
    benign_controls: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class BenchmarkCaseResult:
    fixture_id: str
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float


@dataclass
class BenchmarkReport:
    candidate_sha: str
    environment: str
    cases: list[BenchmarkCaseResult] = field(default_factory=list)
    created_at: int = field(default_factory=lambda: int(time.time()))
    schema_version: str = BENCHMARK_SCHEMA_VERSION

    @property
    def overall_precision(self) -> float:
        tp = sum(c.true_positives for c in self.cases)
        fp = sum(c.false_positives for c in self.cases)
        return tp / (tp + fp) if (tp + fp) > 0 else 1.0

    @property
    def overall_recall(self) -> float:
        tp = sum(c.true_positives for c in self.cases)
        fn = sum(c.false_negatives for c in self.cases)
        return tp / (tp + fn) if (tp + fn) > 0 else 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "candidate_sha": self.candidate_sha,
            "environment": self.environment,
            "created_at": self.created_at,
            "overall_precision": round(self.overall_precision, 4),
            "overall_recall": round(self.overall_recall, 4),
            "cases": [
                {
                    "fixture_id": c.fixture_id,
                    "true_positives": c.true_positives,
                    "false_positives": c.false_positives,
                    "false_negatives": c.false_negatives,
                    "precision": round(c.precision, 4),
                    "recall": round(c.recall, 4),
                    "f1": round(c.f1, 4),
                }
                for c in self.cases
            ],
        }


def evaluate_benchmark_fixture(
    fixture: BenchmarkFixture,
    observed: Sequence[Finding],
) -> BenchmarkCaseResult:
    """Compare deduplicated observed findings against expected ground truth."""
    expected_fps = {finding_fingerprint(f) for f in fixture.expected_findings}
    observed_unique = deduplicate_findings(observed).unique_findings
    observed_fps = {finding_fingerprint(f) for f in observed_unique}

    tp = len(expected_fps & observed_fps)
    fp = len(observed_fps - expected_fps)
    fn = len(expected_fps - observed_fps)

    precision = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (
        (2 * precision * recall) / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )
    return BenchmarkCaseResult(
        fixture_id=fixture.fixture_id,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=precision,
        recall=recall,
        f1=f1,
    )

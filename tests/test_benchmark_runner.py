"""Tests for ground-truth benchmark fixtures and reporting (A276, A281)."""
from __future__ import annotations

from whaxon.core.benchmark import (
    BENCHMARK_SCHEMA_VERSION,
    BenchmarkFixture,
    BenchmarkReport,
    evaluate_benchmark_fixture,
)
from whaxon.core.findings import Finding


def test_benchmark_evaluation_and_report_metrics() -> None:
    expected = (
        Finding(kind="sqli", severity="high", source="sqlmap", data={"url": "https://lab.invalid/item", "parameter": "id"}),
        Finding(kind="xss", severity="medium", source="dalfox", data={"url": "https://lab.invalid/search", "parameter": "q"}),
    )
    fixture = BenchmarkFixture(
        fixture_id="lab-web-01",
        description="Seeded SQLi + XSS ground truth",
        expected_findings=expected,
    )

    observed = [
        expected[0],
        # Duplicate of expected[0] should not inflate TP or FP
        Finding(kind="sqli", severity="high", source="nuclei", data={"url": "https://lab.invalid/item", "parameter": "id"}),
        # One false positive
        Finding(kind="xss", severity="low", source="nuclei", data={"url": "https://lab.invalid/benign", "parameter": "ok"}),
    ]

    case = evaluate_benchmark_fixture(fixture, observed)
    assert case.true_positives == 1
    assert case.false_positives == 1
    assert case.false_negatives == 1
    assert case.precision == 0.5
    assert case.recall == 0.5
    assert case.f1 == 0.5

    report = BenchmarkReport(
        candidate_sha="a46bdc2",
        environment="linux-py312-lab",
        cases=[case],
    )
    payload = report.to_dict()
    assert payload["schema_version"] == BENCHMARK_SCHEMA_VERSION
    assert payload["overall_precision"] == 0.5
    assert payload["overall_recall"] == 0.5

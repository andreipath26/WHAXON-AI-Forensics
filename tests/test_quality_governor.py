from __future__ import annotations

from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedger
from whaxon.quality_governor import QualityGovernor


def test_quality_governor_reports_coverage_and_ai_metrics() -> None:
    ledger = CoverageLedger()
    ledger.record(CoverageEntry("asset", "nmap", "tested_negative", "ev-1"))
    gov = QualityGovernor()
    metrics = gov.snapshot(
        coverage=ledger,
        ai=gov.ai_efficiency(
            total_tokens_in=100,
            total_tokens_out=50,
            total_usd=0.01,
            steps=2,
            max_context_tokens=1000,
        ),
    )
    assert metrics["coverage"]["completeness_ratio"] == 1.0
    assert metrics["ai"]["total_tokens"] == 150

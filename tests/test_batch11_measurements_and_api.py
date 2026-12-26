"""Tests for Batch 11 items 17-20: FP measurement, coverage measurement, AI telemetry, V2 API."""
from __future__ import annotations

from whaxon.ai.telemetry_measurement import measure_ai_efficiency
from whaxon.core import Core
from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedger
from whaxon.core.coverage_measurement import measure_assessment_coverage
from whaxon.core.fp_measurement import measure_false_positive_rates
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def test_measurements_fp_coverage_and_ai_efficiency() -> None:
    fp = measure_false_positive_rates([("nikto", True), ("nikto", False), ("sqlmap", False)])
    assert fp["overall_fp_rate"] == 0.3333
    assert fp["per_tool"]["nikto"]["false_positive_rate"] == 0.5  # type: ignore[index]

    ledger = CoverageLedger()
    ledger.record(CoverageEntry("h1", "nmap", "tested_positive", evidence_ref="ev-1"))
    ledger.record(CoverageEntry("h1", "nikto", "skipped", reason="timeout"))
    cov = measure_assessment_coverage(ledger)
    assert cov["completeness_ratio"] == 0.5
    assert cov["asset_count"] == 1

    eff = measure_ai_efficiency(
        total_tokens_in=2000,
        total_tokens_out=500,
        total_usd=0.02,
        steps=4,
        max_context_tokens=4000,
    )
    assert eff["total_tokens"] == 2500
    assert eff["avg_tokens_per_step"] == 625.0


async def test_v2_provider_health_compat_and_readiness_endpoints(tmp_path) -> None:
    core = Core(data_dir=tmp_path / "data")
    await core.initialize(drain=False)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    client = app.test_client()

    assert client.get("/api/v2/providers/health").status_code == 200
    r_compat = client.get("/api/v2/providers/compat")
    assert r_compat.status_code == 200
    assert r_compat.get_json()["backends"]["bedrock"]["compatible"] is True
    r_ready = client.get("/api/v2/reports/readiness")
    assert r_ready.status_code == 200
    assert r_ready.get_json()["ready"] is True

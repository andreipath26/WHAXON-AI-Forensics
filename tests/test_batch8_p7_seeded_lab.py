"""Batch 8 P7 reproducible seeded measurement lab contract."""
from __future__ import annotations

import json
from pathlib import Path

from scripts.benchmark_batch8_p7_seeded_lab import SEED, main, run_benchmark


def test_seeded_report_is_reproducible_except_runtime_fields() -> None:
    first = run_benchmark(candidate_sha="fixture-sha")
    second = run_benchmark(candidate_sha="fixture-sha")
    for report in (first, second):
        report["timing"] = {"duration_ms": 0, "cpu_ms": 0}
        report["resource"] = {"peak_rss_kib": 0}
        for case in report["cases"]:
            case["timing"] = {"duration_ms": 0}
            case["resource"] = {"cpu_ms": None, "peak_rss_kib": None}
    assert first == second
    assert first["harness"]["seed"] == SEED
    assert first["harness"]["deterministic"] is True
    assert first["retention"]["real_targets_contacted"] is False


def test_report_contains_measurement_contract() -> None:
    report = run_benchmark(candidate_sha="abc123")
    summary = report["summary"]
    assert summary["ground_truth"] > 0
    assert summary["false_positive"] > 0
    assert summary["false_negative"] > 0
    assert 0 <= summary["coverage"] <= 1
    assert report["uncertainty"]["precision"]["lower"] <= report["uncertainty"]["precision"]["estimate"]
    assert report["cost"]["estimated"] == 0.0
    assert report["candidate"]["sha"] == "abc123"
    assert all("evidence_quality" in case for case in report["cases"])


def test_cli_retains_valid_json_report(tmp_path: Path) -> None:
    output = tmp_path / "artifacts" / "p7-report.json"
    assert main(["--candidate-sha", "test-sha", "--report", str(output)]) == 0
    parsed = json.loads(output.read_text(encoding="utf-8"))
    assert parsed["schema"] == "whaxon.batch8.p7.seeded-lab.v1"
    assert parsed["candidate"]["sha"] == "test-sha"
    assert output.stat().st_size > 100


def test_seed_is_locked_to_prevent_untracked_measurement_drift() -> None:
    try:
        run_benchmark(seed=SEED + 1)
    except ValueError as exc:
        assert str(SEED) in str(exc)
    else:
        raise AssertionError("unexpected seed was accepted")

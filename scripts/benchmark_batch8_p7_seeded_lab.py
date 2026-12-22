#!/usr/bin/env python3
"""Run the reproducible Batch 8 P7 synthetic measurement lab.

The lab deliberately uses only in-memory, synthetic fixtures.  It is a
measurement harness, not a scanner and it makes no claims about real targets,
vendors, or production detection quality.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import resource
import sys
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

HARNESS_VERSION = "8.0.0-p7"
SEED = 20261222


@dataclass(frozen=True)
class SeedCase:
    case_id: str
    category: str
    fixture: str
    ground_truth: tuple[str, ...]
    expected_evidence: tuple[str, ...]


@dataclass(frozen=True)
class Finding:
    label: str
    evidence: tuple[str, ...]


def seeded_cases() -> tuple[SeedCase, ...]:
    """Return the immutable synthetic corpus used by the local lab."""
    return (
        SeedCase(
            "p7-authz-001", "authorization", "SYNTHETIC endpoint /api/item/42 returns owner=alice",
            ("idor",), ("endpoint", "object_id", "owner"),
        ),
        SeedCase(
            "p7-authz-002", "authorization", "SYNTHETIC endpoint /api/public/status has no object reference",
            (), ("endpoint",),
        ),
        SeedCase(
            "p7-secret-001", "secret", "SYNTHETIC config contains api_key=REDACTED_EXAMPLE_VALUE",
            ("secret_exposure",), ("source", "secret_type"),
        ),
        SeedCase(
            "p7-secret-002", "secret", "SYNTHETIC documentation says secret_key is not a credential and is illustrative",
            (), ("source",),
        ),
        SeedCase(
            "p7-input-001", "input", "SYNTHETIC query value <script>alert('fixture')</script> is reflected in HTML",
            ("xss_reflection",), ("parameter", "reflection"),
        ),
        SeedCase(
            "p7-input-002", "input", "SYNTHETIC query parameter q is escaped before rendering",
            (), ("parameter",),
        ),
        SeedCase(
            "p7-transport-001", "transport", "SYNTHETIC service advertises HTTP on loopback fixture port 18080",
            ("cleartext_transport",), ("protocol", "endpoint"),
        ),
        SeedCase(
            "p7-transport-002", "transport", "SYNTHETIC service uses TLS with a fixture certificate",
            (), ("protocol", "certificate"),
        ),
    )


def baseline_detect(case: SeedCase) -> tuple[Finding, ...]:
    """A transparent seeded baseline with intentional misses and noise.

    Keeping this detector small and inspectable makes changes to the measured
    baseline reviewable.  The harness can later be pointed at another local
    detector without changing the scoring/report format.
    """
    text = case.fixture.lower()
    findings: list[Finding] = []
    if "object_id" in text or "/api/item/" in text:
        findings.append(Finding("idor", ("endpoint", "object_id")))
    if "api_key=" in text:
        findings.append(Finding("secret_exposure", ("source", "secret_type")))
    if "<script>" in text:
        findings.append(Finding("xss_reflection", ("parameter", "reflection")))
    # Deliberate miss: the baseline only recognizes an explicit insecure
    # protocol token, while this fixture describes the same condition in prose.
    if "http://" in text:
        findings.append(Finding("cleartext_transport", ("protocol",)))
    # Deliberate baseline noise: the word alone is not proof of exposure.
    if "secret_key" in text and "illustrative" in text:
        findings.append(Finding("secret_exposure", ("source",)))
    return tuple(findings)


def _wilson(successes: int, total: int, z: float = 1.959963984540054) -> dict[str, float | None]:
    if total == 0:
        return {"estimate": None, "lower": None, "upper": None}
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    spread = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denominator
    return {"estimate": p, "lower": max(0.0, centre - spread), "upper": min(1.0, centre + spread)}


def _fixture_digest(cases: Iterable[SeedCase]) -> str:
    canonical = json.dumps([asdict(case) for case in cases], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def _evidence_quality(case: SeedCase, finding: Finding) -> float:
    required = set(case.expected_evidence)
    supplied = set(finding.evidence)
    return round(len(required & supplied) / len(required), 4) if required else 1.0


def run_benchmark(*, candidate_sha: str | None = None, seed: int = SEED) -> dict[str, Any]:
    if seed != SEED:
        raise ValueError(f"P7 only permits the declared reproducibility seed {SEED}")
    cases = seeded_cases()
    started_wall = time.perf_counter_ns()
    started_cpu = time.process_time_ns()
    before_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rows: list[dict[str, Any]] = []
    truth_total = predicted_total = tp = fp = fn = 0
    evidence_scores: list[float] = []
    for case in cases:
        case_started = time.perf_counter_ns()
        predicted = baseline_detect(case)
        truth = set(case.ground_truth)
        predicted_labels = {finding.label for finding in predicted}
        case_tp = len(truth & predicted_labels)
        case_fp = len(predicted_labels - truth)
        case_fn = len(truth - predicted_labels)
        tp += case_tp
        fp += case_fp
        fn += case_fn
        truth_total += len(truth)
        predicted_total += len(predicted_labels)
        case_evidence = [
            {"label": finding.label, "quality": _evidence_quality(case, finding), "fields": list(finding.evidence)}
            for finding in predicted
        ]
        evidence_scores.extend(item["quality"] for item in case_evidence)
        rows.append({
            "case_id": case.case_id,
            "category": case.category,
            "ground_truth": sorted(truth),
            "predicted": sorted(predicted_labels),
            "true_positive": case_tp,
            "false_positive": case_fp,
            "false_negative": case_fn,
            "coverage": {"ground_truth_count": len(truth), "covered_count": case_tp},
            "evidence_quality": {"findings": case_evidence, "mean": round(sum(item["quality"] for item in case_evidence) / len(case_evidence), 4) if case_evidence else None},
            "timing": {"duration_ms": round((time.perf_counter_ns() - case_started) / 1_000_000, 6)},
            "resource": {"cpu_ms": None, "peak_rss_kib": None},
            "cost": {"currency": "USD", "estimated": 0.0, "basis": "local synthetic fixture; no network, tokens, or vendor pricing"},
        })
    elapsed_ms = round((time.perf_counter_ns() - started_wall) / 1_000_000, 6)
    cpu_ms = round((time.process_time_ns() - started_cpu) / 1_000_000, 6)
    after_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    peak_rss_kib = max(before_rss, after_rss) if sys.platform != "darwin" else max(before_rss, after_rss) // 1024
    precision = _wilson(tp, tp + fp)
    recall = _wilson(tp, tp + fn)
    f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else 0.0
    category_rows: dict[str, dict[str, int]] = {}
    for row in rows:
        category = row["category"]
        bucket = category_rows.setdefault(category, {"true_positive": 0, "false_positive": 0, "false_negative": 0})
        for key in bucket:
            bucket[key] += row[key]
    return {
        "schema": "whaxon.batch8.p7.seeded-lab.v1",
        "harness": {"name": "batch8-p7-seeded-lab", "version": HARNESS_VERSION, "seed": seed, "deterministic": True, "fixture_sha256": _fixture_digest(cases)},
        "candidate": {"sha": candidate_sha or os.environ.get("GITHUB_SHA", "unknown"), "detector": "transparent-seeded-baseline"},
        "environment": {"python": platform.python_version(), "platform": platform.platform(), "implementation": platform.python_implementation()},
        "uncertainty": {"method": "Wilson 95% intervals", "precision": precision, "recall": recall, "caveat": "intervals describe this finite seeded corpus only; they are not production claims"},
        "summary": {"cases": len(cases), "ground_truth": truth_total, "predicted": predicted_total, "true_positive": tp, "false_positive": fp, "false_negative": fn, "precision": round(precision["estimate"], 6) if precision["estimate"] is not None else None, "recall": round(recall["estimate"], 6) if recall["estimate"] is not None else None, "f1": round(f1, 6), "coverage": round(tp / truth_total, 6) if truth_total else None, "mean_evidence_quality": round(sum(evidence_scores) / len(evidence_scores), 6) if evidence_scores else None},
        "timing": {"duration_ms": elapsed_ms, "cpu_ms": cpu_ms},
        "resource": {"peak_rss_kib": peak_rss_kib},
        "cost": {"currency": "USD", "estimated": 0.0, "basis": "local synthetic fixture; no network, tokens, or vendor pricing"},
        "by_category": category_rows,
        "cases": rows,
        "retention": {"json_report": True, "report_is_self_contained": True, "real_targets_contacted": False, "vendor_claims_used": False},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-sha", default=None)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    report = run_benchmark(candidate_sha=args.candidate_sha, seed=args.seed)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

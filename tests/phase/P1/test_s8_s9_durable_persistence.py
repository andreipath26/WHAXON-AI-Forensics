"""P1 regression coverage for durable S8/S9 finding and coverage state."""
from __future__ import annotations

import copy

import pytest

from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedger, CoverageLedgerError
from whaxon.core.finding_dedup import FindingDeduplicationPool
from whaxon.core.findings import Finding


def test_coverage_snapshot_round_trip_preserves_latest_state_and_history() -> None:
    ledger = CoverageLedger()
    first = CoverageEntry("asset-1", "nmap", "failed", reason="provider timeout")
    second = CoverageEntry("asset-1", "nmap", "tested_negative", evidence_ref="ev-2")
    ledger.record(first)
    ledger.record(second)

    restored = CoverageLedger.from_dict(ledger.to_dict())

    assert restored.entries() == [second]
    assert restored.history() == [first, second]
    assert restored.completeness_summary()["completeness_ratio"] == 1.0


def test_coverage_snapshot_rejects_current_state_that_was_tampered() -> None:
    ledger = CoverageLedger()
    ledger.record(CoverageEntry("asset-1", "nmap", "tested_positive", evidence_ref="ev-1"))
    payload = ledger.to_dict()
    payload["entries"][0]["outcome"] = "skipped"
    payload["entries"][0]["reason"] = "not run"

    with pytest.raises(CoverageLedgerError, match="does not match history"):
        CoverageLedger.from_dict(payload)


def test_finding_pool_round_trip_and_fingerprint_tamper_detection() -> None:
    pool = FindingDeduplicationPool()
    pool.add(Finding(kind="xss", severity="low", source="scanner-a", data={"url": "https://a.test"}))
    pool.add(Finding(kind="xss", severity="high", source="scanner-b", data={"url": "https://a.test"}))

    restored = FindingDeduplicationPool.from_dict(pool.to_dict())
    assert restored.snapshot() == pool.snapshot()

    tampered = copy.deepcopy(pool.to_dict())
    fingerprint = tampered["order"][0]
    tampered["representatives"][fingerprint]["data"]["url"] = "https://evil.test"
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        FindingDeduplicationPool.from_dict(tampered)


def test_finding_pool_rejects_unhashable_fingerprint_order() -> None:
    payload = FindingDeduplicationPool().to_dict()
    payload["order"] = [{"not": "a fingerprint"}]

    with pytest.raises(ValueError, match="order"):
        FindingDeduplicationPool.from_dict(payload)

"""Tests for structured coverage ledger and evidence-backed negative results (A127, A128, A130, A131)."""
from __future__ import annotations

import pytest

from whaxon.core.coverage_ledger import (
    CoverageEntry,
    CoverageLedger,
    CoverageLedgerError,
)


def test_negative_result_requires_evidence_ref() -> None:
    with pytest.raises(CoverageLedgerError, match="evidence_ref"):
        CoverageEntry(asset_id="host-1", capability_id="sqli", outcome="tested_negative")


def test_coverage_ledger_completeness_and_asset_breakdown() -> None:
    ledger = CoverageLedger()
    ledger.record(CoverageEntry("host-1", "nmap", "tested_positive", evidence_ref="ev-1"))
    ledger.record(CoverageEntry("host-1", "sqli", "tested_negative", evidence_ref="ev-2"))
    ledger.record(CoverageEntry("host-2", "nmap", "blocked_by_scope", reason="out of scope"))
    ledger.record(CoverageEntry("host-2", "nikto", "skipped", reason="timeout budget"))

    summary = ledger.completeness_summary()
    assert summary["total_planned"] == 4
    assert summary["executed"] == 2
    assert summary["omitted_or_incomplete"] == 2
    assert summary["completeness_ratio"] == 0.5

    breakdown = ledger.asset_breakdown()
    assert breakdown["host-1"] == {"tested_positive": 1, "tested_negative": 1}
    assert breakdown["host-2"] == {"blocked_by_scope": 1, "skipped": 1}

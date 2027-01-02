"""P1 regression coverage for typed coverage-ledger input boundaries."""
from __future__ import annotations

import pytest

from whaxon.core.coverage_ledger import CoverageEntry, CoverageLedgerError


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("asset_id", 42),
        ("capability_id", {"tool": "nmap"}),
        ("evidence_ref", ["evidence-1"]),
        ("reason", {"why": "skipped"}),
    ],
)
def test_coverage_entry_rejects_non_string_fields_with_domain_error(field, value):
    kwargs = {
        "asset_id": "asset-1",
        "capability_id": "nmap",
        "outcome": "skipped",
        "reason": "operator skipped",
    }
    kwargs[field] = value

    with pytest.raises(CoverageLedgerError):
        CoverageEntry(**kwargs)


def test_tested_negative_requires_string_evidence_reference():
    with pytest.raises(CoverageLedgerError, match="evidence_ref must be a string"):
        CoverageEntry(
            asset_id="asset-1",
            capability_id="nmap",
            outcome="tested_negative",
            evidence_ref=None,
        )


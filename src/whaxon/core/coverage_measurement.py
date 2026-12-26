"""Assessment coverage measurement (A278)."""
from __future__ import annotations

from .coverage_ledger import CoverageLedger


def measure_assessment_coverage(ledger: CoverageLedger) -> dict[str, object]:
    """Compute structured coverage metrics and per-asset completion from CoverageLedger."""
    summary = ledger.completeness_summary()
    assets = ledger.asset_breakdown()
    return {
        "completeness_ratio": summary["completeness_ratio"],
        "total_planned": summary["total_planned"],
        "executed": summary["executed"],
        "omitted_or_incomplete": summary["omitted_or_incomplete"],
        "asset_count": len(assets),
        "by_outcome": summary["by_outcome"],
    }

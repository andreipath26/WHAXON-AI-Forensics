"""Final assessment synthesis (A024): read-only summary from verified records."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import Any

from whaxon.core.findings import Finding


def synthesize_assessment_summary(
    *,
    assessment_id: str,
    verified_findings: Sequence[Finding],
    candidate_count: int,
    coverage_summary: dict[str, Any],
) -> dict[str, Any]:
    """Synthesize a deterministic assessment summary; never promotes candidates."""
    sev_counts = Counter(f.severity.lower() for f in verified_findings)
    return {
        "assessment_id": assessment_id,
        "verified_finding_count": len(verified_findings),
        "unverified_candidate_count": max(0, int(candidate_count)),
        "severity_breakdown": dict(sorted(sev_counts.items())),
        "coverage": dict(coverage_summary),
        "top_verified_kinds": sorted({f.kind for f in verified_findings}),
    }

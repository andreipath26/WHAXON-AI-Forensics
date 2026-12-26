"""Report readiness state evaluator (A141)."""
from __future__ import annotations


def evaluate_report_readiness(
    *,
    unresolved_uncertain_attempts: int,
    missing_evidence_refs: list[str],
    coverage_omissions_disclosed: bool,
) -> dict[str, object]:
    """Determine whether an assessment report is ready for publication."""
    blockers: list[str] = []
    if unresolved_uncertain_attempts > 0:
        blockers.append(f"{unresolved_uncertain_attempts} unresolved uncertain attempt(s)")
    if missing_evidence_refs:
        blockers.append(f"{len(missing_evidence_refs)} missing evidence reference(s)")
    if not coverage_omissions_disclosed:
        blockers.append("coverage omissions not yet disclosed")
    return {
        "ready": len(blockers) == 0,
        "status": "ready" if not blockers else "blocked",
        "blockers": blockers,
    }

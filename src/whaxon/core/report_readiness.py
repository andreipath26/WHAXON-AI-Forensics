"""Report readiness state evaluator (A141)."""
from __future__ import annotations


def evaluate_report_readiness(
    *,
    unresolved_uncertain_attempts: int,
    missing_evidence_refs: list[str],
    coverage_omissions_disclosed: bool,
) -> dict[str, object]:
    """Determine whether an assessment report is ready for publication."""
    if (
        isinstance(unresolved_uncertain_attempts, bool)
        or not isinstance(unresolved_uncertain_attempts, int)
        or unresolved_uncertain_attempts < 0
    ):
        raise ValueError("unresolved_uncertain_attempts must be a non-negative integer")
    if not isinstance(missing_evidence_refs, (list, tuple)):
        raise ValueError("missing_evidence_refs must be a list or tuple")
    if any(not isinstance(ref, str) or not ref.strip() for ref in missing_evidence_refs):
        raise ValueError("missing evidence references must be non-empty strings")
    if not isinstance(coverage_omissions_disclosed, bool):
        raise ValueError("coverage_omissions_disclosed must be a boolean")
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

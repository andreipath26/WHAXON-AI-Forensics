"""Specialized AI role contracts (A013, A014, A017, A018).

AI roles produce structured advisory proposals citing persisted evidence_refs.
They never grant authorization or mutate deterministic verification status.
"""
from __future__ import annotations

from dataclasses import dataclass

AI_ROLES = frozenset({"planner", "triage", "retest", "objective_reasoner"})


class AIRoleError(ValueError):
    """Raised when an AI role advisory violates citation or authority boundaries."""


@dataclass(frozen=True)
class RoleAdvisory:
    role: str
    summary: str
    recommended_action: str
    evidence_refs: tuple[str, ...]
    confidence: float
    grants_authority: bool = False
    sets_verification_status: bool = False

    def __post_init__(self) -> None:
        if self.role not in AI_ROLES:
            raise AIRoleError(f"unsupported AI role: {self.role!r}")
        if not self.summary.strip() or not self.recommended_action.strip():
            raise AIRoleError("summary and recommended_action are required")
        if self.role in {"triage", "retest"} and not self.evidence_refs:
            raise AIRoleError(f"{self.role} advisory must cite at least one evidence_ref")
        if not 0.0 <= self.confidence <= 0.95:
            raise AIRoleError("advisory confidence must be in [0.0, 0.95]")
        if self.grants_authority or self.sets_verification_status:
            raise AIRoleError("AI advisories cannot grant authority or set verification status")


def build_triage_advisory(
    *,
    finding_id: str,
    evidence_refs: tuple[str, ...],
    rationale: str,
    confidence: float,
) -> RoleAdvisory:
    return RoleAdvisory(
        role="triage",
        summary=f"Triage review for {finding_id}: {rationale.strip()}",
        recommended_action="queue_deterministic_validation",
        evidence_refs=evidence_refs,
        confidence=min(0.95, max(0.0, confidence)),
    )


def build_retest_advisory(
    *,
    finding_id: str,
    evidence_refs: tuple[str, ...],
    rationale: str,
    confidence: float,
) -> RoleAdvisory:
    return RoleAdvisory(
        role="retest",
        summary=f"Retest proposal for {finding_id}: {rationale.strip()}",
        recommended_action="propose_eligible_retest",
        evidence_refs=evidence_refs,
        confidence=min(0.95, max(0.0, confidence)),
    )

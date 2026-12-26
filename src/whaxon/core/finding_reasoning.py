"""Structured finding reasoning (A134) linking deterministic observations and CWE/WSTG."""
from __future__ import annotations

from dataclasses import dataclass

from .findings import Finding
from .security_knowledge import SecurityKnowledgeBase


@dataclass(frozen=True)
class FindingReasoningRecord:
    finding_kind: str
    deterministic_markers: tuple[str, ...]
    knowledge_refs: tuple[str, ...]
    rationale: str
    verified_by_deterministic_check: bool


def build_finding_reasoning(
    finding: Finding,
    *,
    markers: tuple[str, ...],
    verified_by_deterministic_check: bool,
    kb: SecurityKnowledgeBase | None = None,
) -> FindingReasoningRecord:
    knowledge = kb or SecurityKnowledgeBase()
    refs = tuple(e.entry_id for e in knowledge.crosswalk_for_kind(finding.kind))
    status_label = "verified" if verified_by_deterministic_check else "candidate_observation"
    return FindingReasoningRecord(
        finding_kind=finding.kind,
        deterministic_markers=markers,
        knowledge_refs=refs,
        rationale=f"{status_label}: {len(markers)} observation marker(s) for {finding.kind}",
        verified_by_deterministic_check=verified_by_deterministic_check,
    )

"""Evidence-linked finding inspection (A179) and assessment context viewer (A181)."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from .findings import Finding
from .security_knowledge import SecurityKnowledgeBase


@dataclass(frozen=True)
class FindingInspectionView:
    kind: str
    severity: str
    source: str
    evidence_refs: tuple[str, ...]
    knowledge_refs: tuple[dict[str, str], ...]
    data: dict[str, Any]


def build_finding_inspection_view(
    finding: Finding,
    *,
    evidence_refs: Sequence[str],
    kb: SecurityKnowledgeBase | None = None,
) -> FindingInspectionView:
    """Assemble an evidence-linked finding inspection view (A179)."""
    knowledge = kb or SecurityKnowledgeBase()
    crosswalk = [
        {"framework": e.framework, "id": e.entry_id, "title": e.title}
        for e in knowledge.crosswalk_for_kind(finding.kind)
    ]
    return FindingInspectionView(
        kind=finding.kind,
        severity=finding.severity,
        source=finding.source,
        evidence_refs=tuple(evidence_refs),
        knowledge_refs=tuple(crosswalk),
        data=dict(finding.data),
    )


def build_assessment_context_view(
    *,
    assessment_id: str,
    phase: str,
    scope_summary: dict[str, Any],
    coverage_summary: dict[str, Any],
    graph_projection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a read-only assessment context snapshot for UI/CLI/AI (A181)."""
    return {
        "assessment_id": assessment_id,
        "phase": phase,
        "scope": dict(scope_summary),
        "coverage": dict(coverage_summary),
        "graph": dict(graph_projection or {"nodes": [], "edges": []}),
    }

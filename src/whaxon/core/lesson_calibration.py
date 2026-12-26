"""Calibrated confidence (A007) and scope-isolated evidence-linked lessons (A032, A265, A266)."""
from __future__ import annotations

from dataclasses import dataclass


class LessonIsolationError(ValueError):
    """Raised when lesson extraction or retrieval violates scope or evidence rules."""


def calibrated_confidence(
    *,
    base_score: float,
    evidence_count: int,
    verified_count: int = 0,
    contradicted_count: int = 0,
) -> float:
    """Compute bounded heuristic confidence; never reaches 1.0 without deterministic proof."""
    if not 0.0 <= base_score <= 1.0:
        raise ValueError("base_score must be in [0.0, 1.0]")
    if evidence_count < 0 or verified_count < 0 or contradicted_count < 0:
        raise ValueError("counts must be non-negative")

    score = base_score * 0.65
    score += min(0.20, evidence_count * 0.05)
    score += min(0.10, verified_count * 0.05)
    score -= min(0.50, contradicted_count * 0.20)
    return round(max(0.05, min(0.95, score)), 4)


@dataclass(frozen=True)
class EvidenceLinkedLesson:
    lesson_id: str
    scope_id: str
    assessment_id: str
    summary: str
    evidence_refs: tuple[str, ...]
    confidence: float
    verified: bool = False


def extract_evidence_linked_lesson(
    *,
    lesson_id: str,
    scope_id: str,
    assessment_id: str,
    summary: str,
    evidence_refs: tuple[str, ...],
    base_score: float = 0.6,
    verified_count: int = 0,
) -> EvidenceLinkedLesson:
    """Create an evidence-linked lesson bound to a specific scope and assessment."""
    if not scope_id.strip() or not assessment_id.strip():
        raise LessonIsolationError("scope_id and assessment_id are required")
    if not evidence_refs:
        raise LessonIsolationError("lesson extraction requires at least one evidence_ref")
    if not summary.strip():
        raise LessonIsolationError("lesson summary must be non-empty")

    conf = calibrated_confidence(
        base_score=base_score,
        evidence_count=len(evidence_refs),
        verified_count=verified_count,
    )
    return EvidenceLinkedLesson(
        lesson_id=lesson_id,
        scope_id=scope_id,
        assessment_id=assessment_id,
        summary=summary.strip(),
        evidence_refs=tuple(evidence_refs),
        confidence=conf,
        verified=verified_count > 0,
    )


def filter_lessons_for_scope(
    lessons: list[EvidenceLinkedLesson],
    *,
    scope_id: str,
) -> list[EvidenceLinkedLesson]:
    """Enforce strict scope/tenant isolation when retrieving historical lessons (A265)."""
    target = scope_id.strip()
    if not target:
        raise LessonIsolationError("scope_id is required for lesson retrieval")
    return [lesson for lesson in lessons if lesson.scope_id == target]

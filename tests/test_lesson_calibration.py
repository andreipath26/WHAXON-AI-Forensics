"""Tests for calibrated confidence and scope-isolated lessons (A007, A032, A265, A266)."""
from __future__ import annotations

import pytest

from whaxon.core.lesson_calibration import (
    LessonIsolationError,
    calibrated_confidence,
    extract_evidence_linked_lesson,
    filter_lessons_for_scope,
)


def test_calibrated_confidence_bounds_and_contradiction_decay() -> None:
    high = calibrated_confidence(base_score=1.0, evidence_count=10, verified_count=3)
    assert high == 0.95  # never claims 1.0 heuristic certainty

    decayed = calibrated_confidence(
        base_score=0.9, evidence_count=2, contradicted_count=2
    )
    assert decayed < 0.4


def test_lesson_extraction_and_scope_isolation() -> None:
    with pytest.raises(LessonIsolationError, match="evidence_ref"):
        extract_evidence_linked_lesson(
            lesson_id="l-1",
            scope_id="scope-a",
            assessment_id="assess-1",
            summary="Missing auth",
            evidence_refs=(),
        )

    l1 = extract_evidence_linked_lesson(
        lesson_id="l-1",
        scope_id="scope-a",
        assessment_id="assess-1",
        summary="Verify session cookie flags",
        evidence_refs=("ev-1",),
        verified_count=1,
    )
    l2 = extract_evidence_linked_lesson(
        lesson_id="l-2",
        scope_id="scope-b",
        assessment_id="assess-2",
        summary="Other tenant lesson",
        evidence_refs=("ev-2",),
    )
    assert [l.lesson_id for l in filter_lessons_for_scope([l1, l2], scope_id="scope-a")] == ["l-1"]

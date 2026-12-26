from __future__ import annotations

from whaxon.core.historical_lesson_viewer import HistoricalLessonViewer
from whaxon.core.lesson_records import (
    Applicability,
    ConfidenceInputs,
    LessonRecord,
    SourceRecordRef,
)


def _lesson() -> LessonRecord:
    return LessonRecord(
        lesson_id="lesson-1",
        assessment_id="assessment-1",
        outcome="positive",
        statement="Evidence was reproducible",
        applicability=Applicability(),
        confidence_inputs=ConfidenceInputs(
            evidence_quality=1.0,
            target_similarity=1.0,
            applicability=1.0,
            reviewer_reliability=1.0,
        ),
        source_refs=(SourceRecordRef("finding", "f-1", "a" * 64),),
        created_at="2026-12-26T00:00:00Z",
        created_by="operator",
    )


def test_historical_lesson_viewer_filters_read_only_records() -> None:
    viewer = HistoricalLessonViewer()
    viewer.add(_lesson())
    assert viewer.list(assessment_id="assessment-1")[0]["lesson_id"] == "lesson-1"
    assert viewer.get("lesson-1")["review_state"] == "pending"

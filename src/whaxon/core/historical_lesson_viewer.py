"""Read-only historical lesson viewer with review-state filtering."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from .lesson_records import LessonRecord


@dataclass
class HistoricalLessonViewer:
    """Stores immutable lesson records and exposes safe read-only views."""

    _records: dict[str, LessonRecord] = field(default_factory=dict)

    def add(self, lesson: LessonRecord) -> None:
        existing = self._records.get(lesson.lesson_id)
        if existing is not None and lesson.version <= existing.version:
            raise ValueError("lesson versions must increase monotonically")
        self._records[lesson.lesson_id] = lesson

    def list(
        self,
        *,
        assessment_id: str | None = None,
        review_state: str | None = None,
        outcome: str | None = None,
    ) -> list[dict[str, Any]]:
        records: Iterable[LessonRecord] = self._records.values()
        if assessment_id:
            records = (x for x in records if x.assessment_id == assessment_id)
        if review_state:
            records = (x for x in records if x.review_state == review_state)
        if outcome:
            records = (x for x in records if x.outcome == outcome)
        return [self._safe(x) for x in sorted(records, key=lambda x: (x.created_at, x.lesson_id))]

    def get(self, lesson_id: str) -> dict[str, Any] | None:
        record = self._records.get(lesson_id)
        return self._safe(record) if record is not None else None

    @staticmethod
    def _safe(record: LessonRecord) -> dict[str, Any]:
        value = asdict(record)
        value["review_state"] = record.review_state
        # The viewer never exposes mutable authority or hidden credentials.
        return value

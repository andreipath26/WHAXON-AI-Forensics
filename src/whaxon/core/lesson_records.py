"""Versioned, evidence-linked lesson records for shadow-only learning.

This module is deliberately deterministic and has no AI, provider, database, or
execution side effects. Persistence and caller authorization remain outside it.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from collections.abc import Sequence
from typing import Literal

LessonOutcome = Literal["positive", "negative", "inconclusive"]
ReviewState = Literal["pending", "accepted", "rejected", "withdrawn"]
ReviewDecision = Literal["accepted", "rejected"]
Usefulness = Literal["useful", "not_useful", "inconclusive"]
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP_RE = re.compile(r".*(?:Z|[+-]\d{2}:\d{2})$")


def _text(value: object, label: str, *, max_length: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{label} must be non-empty text of at most {max_length} characters")
    if "\x00" in value:
        raise ValueError(f"{label} must not contain NUL")
    return value.strip()


def _timestamp(value: object, label: str) -> str:
    text = _text(value, label, max_length=64)
    if not _TIMESTAMP_RE.fullmatch(text):
        raise ValueError(f"{label} must be an ISO-8601 timestamp with timezone")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{label} must include a timezone")
    return parsed.isoformat().replace("+00:00", "Z")


def _unit_interval(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number from 0 to 1")
    number = float(value)
    if not math.isfinite(number) or not 0 <= number <= 1:
        raise ValueError(f"{label} must be a finite number from 0 to 1")
    return number


def _canonical_digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _string_tuple(values: object, label: str) -> tuple[str, ...]:
    if not isinstance(values, (tuple, list)):
        raise ValueError(f"{label} must be an array of strings")
    normalized = tuple(_text(value, label) for value in values)
    if len(set(normalized)) != len(normalized):
        raise ValueError(f"{label} values must be unique")
    return tuple(sorted(normalized))


@dataclass(frozen=True)
class SourceRecordRef:
    """Immutable pointer to the source record and the digest reviewed."""

    record_type: str
    record_id: str
    record_digest: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "record_type", _text(self.record_type, "record_type", max_length=64))
        object.__setattr__(self, "record_id", _text(self.record_id, "record_id"))
        if not isinstance(self.record_digest, str) or not _SHA256_RE.fullmatch(self.record_digest):
            raise ValueError("record_digest must be a lowercase SHA-256 digest")

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class Applicability:
    """Explicit applicability selectors; an empty selector means unrestricted."""

    target_ids: tuple[str, ...] = ()
    asset_kinds: tuple[str, ...] = ()
    capability_ids: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("target_ids", "asset_kinds", "capability_ids", "conditions"):
            object.__setattr__(self, name, _string_tuple(getattr(self, name), name))

    def matches(self, *, target_id: str, asset_kind: str, capability_id: str) -> bool:
        checks = (
            (self.target_ids, target_id),
            (self.asset_kinds, asset_kind),
            (self.capability_ids, capability_id),
        )
        return all(not allowed or actual in allowed for allowed, actual in checks)

    def to_dict(self) -> dict[str, list[str]]:
        return {key: list(value) for key, value in asdict(self).items()}


@dataclass(frozen=True)
class ConfidenceInputs:
    """Auditable factors; score uses fixed weights and a deterministic age decay."""

    evidence_quality: float
    target_similarity: float
    applicability: float
    reviewer_reliability: float
    age_days: float = 0.0

    def __post_init__(self) -> None:
        for name in ("evidence_quality", "target_similarity", "applicability", "reviewer_reliability"):
            object.__setattr__(self, name, _unit_interval(getattr(self, name), name))
        age = self.age_days
        if isinstance(age, bool) or not isinstance(age, (int, float)) or not math.isfinite(float(age)) or age < 0:
            raise ValueError("age_days must be a finite nonnegative number")
        object.__setattr__(self, "age_days", float(age))

    @property
    def score(self) -> float:
        weighted = (
            self.evidence_quality * 0.35
            + self.target_similarity * 0.25
            + self.applicability * 0.25
            + self.reviewer_reliability * 0.15
        )
        # Ten-year half-life keeps age impact explicit and reproducible.
        return round(weighted * (0.5 ** (self.age_days / 3650.0)), 6)

    def to_dict(self) -> dict[str, float]:
        return {**asdict(self), "score": self.score}


@dataclass(frozen=True)
class LessonRecord:
    """One immutable lesson revision with explicit review and source lineage."""

    lesson_id: str
    assessment_id: str
    outcome: LessonOutcome
    statement: str
    applicability: Applicability
    confidence_inputs: ConfidenceInputs
    source_refs: tuple[SourceRecordRef, ...]
    created_at: str
    created_by: str
    version: int = 1
    supersedes_revision_id: str | None = None
    review_state: ReviewState = "pending"
    reviewer: str | None = None
    reviewed_at: str | None = None
    review_note: str = ""
    withdrawn_by: str | None = None
    withdrawn_at: str | None = None
    withdrawal_reason: str = ""

    def __post_init__(self) -> None:
        for name in ("lesson_id", "assessment_id", "created_by"):
            object.__setattr__(self, name, _text(getattr(self, name), name))
        if self.outcome not in ("positive", "negative", "inconclusive"):
            raise ValueError("outcome must be positive, negative, or inconclusive")
        object.__setattr__(self, "statement", _text(self.statement, "statement", max_length=4000))
        if not isinstance(self.applicability, Applicability):
            raise TypeError("applicability must be an Applicability")
        if not isinstance(self.confidence_inputs, ConfidenceInputs):
            raise TypeError("confidence_inputs must be ConfidenceInputs")
        if not isinstance(self.source_refs, (tuple, list)) or not self.source_refs:
            raise ValueError("at least one source record reference is required")
        refs = tuple(sorted(self.source_refs, key=lambda ref: (ref.record_type, ref.record_id)))
        if any(not isinstance(ref, SourceRecordRef) for ref in refs):
            raise TypeError("source_refs must contain SourceRecordRef values")
        if len({(ref.record_type, ref.record_id) for ref in refs}) != len(refs):
            raise ValueError("source_refs must not contain duplicate records")
        object.__setattr__(self, "source_refs", refs)
        object.__setattr__(self, "created_at", _timestamp(self.created_at, "created_at"))
        if type(self.version) is not int or self.version < 1:
            raise ValueError("version must be a positive integer")
        if self.version == 1 and self.supersedes_revision_id is not None:
            raise ValueError("version 1 cannot supersede another revision")
        if self.version > 1 and (
            not isinstance(self.supersedes_revision_id, str)
            or not _SHA256_RE.fullmatch(self.supersedes_revision_id)
        ):
            raise ValueError("revised lessons require a prior revision SHA-256")
        if self.review_state not in ("pending", "accepted", "rejected", "withdrawn"):
            raise ValueError("unsupported review_state")
        if self.reviewer is not None:
            object.__setattr__(self, "reviewer", _text(self.reviewer, "reviewer"))
        if self.reviewed_at is not None:
            object.__setattr__(self, "reviewed_at", _timestamp(self.reviewed_at, "reviewed_at"))
        object.__setattr__(self, "review_note", self.review_note.strip() if isinstance(self.review_note, str) else "")
        if self.review_state in ("accepted", "rejected") and (not self.reviewer or not self.reviewed_at):
            raise ValueError("reviewed lessons require reviewer and reviewed_at")
        if self.review_state == "withdrawn":
            if not self.withdrawn_by or not self.withdrawn_at or not self.withdrawal_reason.strip():
                raise ValueError("withdrawn lessons require actor, timestamp, and reason")
            object.__setattr__(self, "withdrawn_by", _text(self.withdrawn_by, "withdrawn_by"))
            object.__setattr__(self, "withdrawn_at", _timestamp(self.withdrawn_at, "withdrawn_at"))
            object.__setattr__(self, "withdrawal_reason", _text(self.withdrawal_reason, "withdrawal_reason", max_length=2000))

    @property
    def revision_id(self) -> str:
        return _canonical_digest({
            "lesson_id": self.lesson_id,
            "version": self.version,
            "supersedes_revision_id": self.supersedes_revision_id,
            "assessment_id": self.assessment_id,
            "outcome": self.outcome,
            "statement": self.statement,
            "applicability": self.applicability.to_dict(),
            "confidence_inputs": self.confidence_inputs.to_dict(),
            "source_refs": [ref.to_dict() for ref in self.source_refs],
        })

    def to_dict(self) -> dict:
        return {
            "schema_version": "whaxon.lesson.v1",
            "lesson_id": self.lesson_id,
            "revision_id": self.revision_id,
            "assessment_id": self.assessment_id,
            "outcome": self.outcome,
            "statement": self.statement,
            "applicability": self.applicability.to_dict(),
            "confidence_inputs": self.confidence_inputs.to_dict(),
            "source_refs": [ref.to_dict() for ref in self.source_refs],
            "created_at": self.created_at,
            "created_by": self.created_by,
            "version": self.version,
            "supersedes_revision_id": self.supersedes_revision_id,
            "review_state": self.review_state,
            "reviewer": self.reviewer,
            "reviewed_at": self.reviewed_at,
            "review_note": self.review_note,
            "withdrawn_by": self.withdrawn_by,
            "withdrawn_at": self.withdrawn_at,
            "withdrawal_reason": self.withdrawal_reason,
        }


def stable_lesson_id(
    assessment_id: str,
    outcome: LessonOutcome,
    source_refs: Sequence[SourceRecordRef],
) -> str:
    """Return a stable ID for the same assessment/outcome/source set."""
    assessment_id = _text(assessment_id, "assessment_id")
    if outcome not in ("positive", "negative", "inconclusive"):
        raise ValueError("unsupported lesson outcome")
    refs = sorted((ref.to_dict() for ref in source_refs), key=lambda x: (x["record_type"], x["record_id"]))
    return "lesson_" + _canonical_digest({
        "assessment_id": assessment_id,
        "outcome": outcome,
        "source_refs": refs,
    })[:32]


def create_lesson(
    *,
    assessment_id: str,
    outcome: LessonOutcome,
    statement: str,
    applicability: Applicability,
    confidence_inputs: ConfidenceInputs,
    source_refs: Sequence[SourceRecordRef],
    created_at: str,
    created_by: str,
) -> LessonRecord:
    refs = tuple(source_refs)
    return LessonRecord(
        lesson_id=stable_lesson_id(assessment_id, outcome, refs),
        assessment_id=assessment_id,
        outcome=outcome,
        statement=statement,
        applicability=applicability,
        confidence_inputs=confidence_inputs,
        source_refs=refs,
        created_at=created_at,
        created_by=created_by,
    )


def review_lesson(
    lesson: LessonRecord,
    *,
    reviewer: str,
    decision: ReviewDecision,
    reviewed_at: str,
    note: str = "",
) -> LessonRecord:
    if lesson.review_state != "pending":
        raise ValueError("only pending lessons can be reviewed")
    if decision not in ("accepted", "rejected"):
        raise ValueError("decision must be accepted or rejected")
    return replace(
        lesson,
        review_state=decision,
        reviewer=reviewer,
        reviewed_at=reviewed_at,
        review_note=note,
    )


def revise_lesson(
    lesson: LessonRecord,
    *,
    statement: str,
    applicability: Applicability,
    confidence_inputs: ConfidenceInputs,
    source_refs: Sequence[SourceRecordRef],
    created_at: str,
    created_by: str,
) -> LessonRecord:
    if lesson.review_state == "withdrawn":
        raise ValueError("withdrawn lessons cannot be revised")
    return LessonRecord(
        lesson_id=lesson.lesson_id,
        assessment_id=lesson.assessment_id,
        outcome=lesson.outcome,
        statement=statement,
        applicability=applicability,
        confidence_inputs=confidence_inputs,
        source_refs=tuple(source_refs),
        created_at=created_at,
        created_by=created_by,
        version=lesson.version + 1,
        supersedes_revision_id=lesson.revision_id,
    )


def withdraw_lesson(
    lesson: LessonRecord,
    *,
    actor: str,
    at: str,
    reason: str,
) -> LessonRecord:
    if lesson.review_state == "withdrawn":
        raise ValueError("lesson is already withdrawn")
    return replace(
        lesson,
        review_state="withdrawn",
        withdrawn_by=actor,
        withdrawn_at=at,
        withdrawal_reason=reason,
    )


def eligible_lessons(
    lessons: Sequence[LessonRecord],
    *,
    assessment_id: str,
    target_id: str,
    asset_kind: str,
    capability_id: str,
) -> tuple[LessonRecord, ...]:
    """Return accepted, applicable lessons for exactly one assessment."""
    superseded = {
        lesson.supersedes_revision_id
        for lesson in lessons
        if lesson.supersedes_revision_id is not None
    }
    return tuple(sorted(
        (
            lesson for lesson in lessons
            if lesson.assessment_id == assessment_id
            and lesson.review_state == "accepted"
            and lesson.revision_id not in superseded
            and lesson.applicability.matches(
                target_id=target_id, asset_kind=asset_kind, capability_id=capability_id,
            )
        ),
        key=lambda lesson: (-lesson.confidence_inputs.score, lesson.lesson_id),
    ))


@dataclass(frozen=True)
class ShadowEvaluation:
    """Human- or fixture-recorded usefulness observation; never affects execution."""

    assessment_id: str
    lesson_revision_id: str
    evaluation_key: str
    usefulness: Usefulness
    relevance: float
    recorded_at: str
    rationale: str
    affects_execution: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "assessment_id", _text(self.assessment_id, "assessment_id"))
        if not isinstance(self.lesson_revision_id, str) or not _SHA256_RE.fullmatch(self.lesson_revision_id):
            raise ValueError("lesson_revision_id must be a SHA-256 digest")
        object.__setattr__(self, "evaluation_key", _text(self.evaluation_key, "evaluation_key"))
        if self.usefulness not in ("useful", "not_useful", "inconclusive"):
            raise ValueError("unsupported usefulness outcome")
        object.__setattr__(self, "relevance", _unit_interval(self.relevance, "relevance"))
        object.__setattr__(self, "recorded_at", _timestamp(self.recorded_at, "recorded_at"))
        object.__setattr__(self, "rationale", _text(self.rationale, "rationale", max_length=2000))
        if self.affects_execution:
            raise ValueError("shadow evaluations cannot affect execution")

    @property
    def evaluation_id(self) -> str:
        return "shadow_" + _canonical_digest({
            "assessment_id": self.assessment_id,
            "lesson_revision_id": self.lesson_revision_id,
            "evaluation_key": self.evaluation_key,
        })[:32]

    def to_dict(self) -> dict:
        return {
            "schema_version": "whaxon.lesson-shadow.v1",
            "evaluation_id": self.evaluation_id,
            **asdict(self),
        }


def summarize_usefulness(evaluations: Sequence[ShadowEvaluation]) -> dict[str, int | float]:
    """Aggregate shadow observations with explicit denominators."""
    total = len(evaluations)
    useful = sum(item.usefulness == "useful" for item in evaluations)
    not_useful = sum(item.usefulness == "not_useful" for item in evaluations)
    inconclusive = sum(item.usefulness == "inconclusive" for item in evaluations)
    decided = useful + not_useful
    return {
        "evaluation_count": total,
        "useful_count": useful,
        "not_useful_count": not_useful,
        "inconclusive_count": inconclusive,
        "decided_count": decided,
        "usefulness_rate": round(useful / decided, 6) if decided else 0.0,
        "mean_relevance": round(sum(item.relevance for item in evaluations) / total, 6) if total else 0.0,
    }


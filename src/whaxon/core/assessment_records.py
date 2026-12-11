"""Versioned, immutable identity and provenance records for assessment state.

Persistence and policy boundaries must verify each record's parent identity before
accepting it. IDs are supplied by the owning service and remain stable across
serialization and migrations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import ClassVar

try:
    from whaxon.core.target_identity import normalize_target
except ModuleNotFoundError as exc:
    # Let the module's non-target records remain usable in standalone tooling.
    # Asset construction fails clearly until WHAXON's canonical parser is wired.
    if exc.name not in {"whaxon", "whaxon.core"}:
        raise
    normalize_target = None  # type: ignore[assignment]  # optional parser in standalone tooling


ORGANIZATION_SCHEMA_VERSION = "whaxon.organization.v1"
ASSESSMENT_SCHEMA_VERSION = "whaxon.assessment.v1"
ASSET_SCHEMA_VERSION = "whaxon.asset.v1"
GRAPH_RECORD_SCHEMA_VERSION = "whaxon.graph-record.v1"
RECORD_RELATION_SCHEMA_VERSION = "whaxon.record-relation.v1"
ASSESSMENT_OUTCOME_SCHEMA_VERSION = "whaxon.assessment-outcome.v1"


def _stable_id(value: object, label: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value) > 256
        or any(ord(char) < 33 or ord(char) == 127 for char in value)
    ):
        raise ValueError(f"{label} must be a stable, non-empty identifier")
    return value


def _text(value: object, label: str, *, optional: bool = False) -> str:
    if optional and value == "":
        return ""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{label} must be non-empty text")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError(f"{label} must not contain control characters")
    return value


def _string_ids(values: object, label: str) -> tuple[str, ...]:
    if not isinstance(values, (tuple, list)):
        raise TypeError(f"{label} must be an array of stable identifiers")
    result = tuple(_stable_id(value, label) for value in values)
    if len(set(result)) != len(result):
        raise ValueError(f"{label} must not contain duplicates")
    return result


def _record_dict(value: object, label: str, version: str, allowed: set[str]) -> dict:
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    if value.get("schema_version") != version:
        raise ValueError(f"unsupported {label} schema version")
    unknown = set(value) - allowed - {"schema_version"}
    if unknown:
        raise ValueError(f"unknown {label} fields: {sorted(unknown)}")
    return value


@dataclass(frozen=True)
class Organization:
    id: str
    name: str
    schema_version: ClassVar[str] = ORGANIZATION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        _stable_id(self.id, "organization id")
        _text(self.name, "organization name")

    def to_dict(self) -> dict:
        return {"schema_version": self.schema_version, "id": self.id, "name": self.name}

    @classmethod
    def from_dict(cls, value: dict) -> Organization:
        doc = _record_dict(value, "organization", cls.schema_version, {"id", "name"})
        return cls(id=doc["id"], name=doc["name"])


@dataclass(frozen=True)
class Assessment:
    id: str
    organization_id: str
    name: str
    status: str = "draft"
    schema_version: ClassVar[str] = ASSESSMENT_SCHEMA_VERSION
    _STATUSES: ClassVar[frozenset[str]] = frozenset(
        {"draft", "active", "completed", "cancelled", "archived"}
    )

    def __post_init__(self) -> None:
        _stable_id(self.id, "assessment id")
        _stable_id(self.organization_id, "organization id")
        _text(self.name, "assessment name")
        if self.status not in self._STATUSES:
            raise ValueError("unsupported assessment status")

    def validate_organization(self, organization: Organization) -> None:
        if not isinstance(organization, Organization) or organization.id != self.organization_id:
            raise ValueError("assessment organization identity mismatch")

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "organization_id": self.organization_id,
            "name": self.name,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, value: dict) -> Assessment:
        doc = _record_dict(
            value, "assessment", cls.schema_version,
            {"id", "organization_id", "name", "status"},
        )
        return cls(
            id=doc["id"], organization_id=doc["organization_id"],
            name=doc["name"], status=doc.get("status", "draft"),
        )


@dataclass(frozen=True)
class Asset:
    id: str
    organization_id: str
    assessment_id: str
    target: str
    asset_type: str = "unknown"
    display_name: str = ""
    target_kind: str | None = None
    schema_version: ClassVar[str] = ASSET_SCHEMA_VERSION

    def __post_init__(self) -> None:
        _stable_id(self.id, "asset id")
        _stable_id(self.organization_id, "organization id")
        _stable_id(self.assessment_id, "assessment id")
        _text(self.asset_type, "asset type")
        if self.display_name:
            _text(self.display_name, "asset display name")
        if normalize_target is None:
            raise RuntimeError(
                "Asset requires whaxon.core.target_identity.normalize_target"
            )
        canonical_target, target_kind = normalize_target(self.target)
        if not canonical_target or target_kind not in {"host", "ip", "url"}:
            raise ValueError("asset target is not a valid canonical host, IP, or URL")
        # A serialized asset retains how the target was originally classified
        # (for example a URL normalizes to its host). New assets derive it.
        if self.target_kind is not None and self.target_kind not in {"host", "ip", "url"}:
            raise ValueError("unsupported asset target kind")
        object.__setattr__(self, "target", canonical_target)
        object.__setattr__(self, "target_kind", self.target_kind or target_kind)

    def validate_assessment(self, assessment: Assessment) -> None:
        if (
            not isinstance(assessment, Assessment)
            or assessment.id != self.assessment_id
            or assessment.organization_id != self.organization_id
        ):
            raise ValueError("asset assessment or organization identity mismatch")

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "organization_id": self.organization_id,
            "assessment_id": self.assessment_id,
            "target": self.target,
            "target_kind": self.target_kind,
            "asset_type": self.asset_type,
            "display_name": self.display_name,
        }

    @classmethod
    def from_dict(cls, value: dict) -> Asset:
        doc = _record_dict(
            value, "asset", cls.schema_version,
            {
                "id", "organization_id", "assessment_id", "target",
                "target_kind", "asset_type", "display_name",
            },
        )
        asset = cls(
            id=doc["id"], organization_id=doc["organization_id"],
            assessment_id=doc["assessment_id"], target=doc["target"],
            asset_type=doc.get("asset_type", "unknown"),
            display_name=doc.get("display_name", ""),
            target_kind=doc.get("target_kind"),
        )
        return asset


@dataclass(frozen=True)
class GraphRecord:
    id: str
    organization_id: str
    assessment_id: str
    record_type: str
    source_record_ids: tuple[str, ...] = ()
    schema_version: ClassVar[str] = GRAPH_RECORD_SCHEMA_VERSION

    def __post_init__(self) -> None:
        _stable_id(self.id, "graph record id")
        _stable_id(self.organization_id, "organization id")
        _stable_id(self.assessment_id, "assessment id")
        _text(self.record_type, "record type")
        object.__setattr__(
            self, "source_record_ids",
            _string_ids(self.source_record_ids, "source record ids"),
        )

    def validate_assessment(self, assessment: Assessment) -> None:
        if (
            not isinstance(assessment, Assessment)
            or assessment.id != self.assessment_id
            or assessment.organization_id != self.organization_id
        ):
            raise ValueError("graph record assessment or organization identity mismatch")

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "organization_id": self.organization_id,
            "assessment_id": self.assessment_id,
            "record_type": self.record_type,
            "source_record_ids": list(self.source_record_ids),
        }

    @classmethod
    def from_dict(cls, value: dict) -> GraphRecord:
        doc = _record_dict(
            value, "graph record", cls.schema_version,
            {"id", "organization_id", "assessment_id", "record_type", "source_record_ids"},
        )
        return cls(
            id=doc["id"], organization_id=doc["organization_id"],
            assessment_id=doc["assessment_id"], record_type=doc["record_type"],
            source_record_ids=tuple(doc.get("source_record_ids", ())),
        )


@dataclass(frozen=True)
class RecordRelation:
    id: str
    organization_id: str
    assessment_id: str
    source_id: str
    target_id: str
    relation_type: str
    schema_version: ClassVar[str] = RECORD_RELATION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name, value in (
            ("relation id", self.id), ("organization id", self.organization_id),
            ("assessment id", self.assessment_id), ("source record id", self.source_id),
            ("target record id", self.target_id),
        ):
            _stable_id(value, name)
        _text(self.relation_type, "relation type")
        if self.source_id == self.target_id:
            raise ValueError("record relation endpoints must be distinct")

    def validate_endpoints(self, source: GraphRecord, target: GraphRecord) -> None:
        expected = (self.organization_id, self.assessment_id)
        if (
            not isinstance(source, GraphRecord)
            or not isinstance(target, GraphRecord)
            or source.id != self.source_id
            or target.id != self.target_id
            or (source.organization_id, source.assessment_id) != expected
            or (target.organization_id, target.assessment_id) != expected
        ):
            raise ValueError("relation endpoints must match its organization and assessment")

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "organization_id": self.organization_id,
            "assessment_id": self.assessment_id,
            "source_id": self.source_id,
            "target_id": self.target_id,
            "relation_type": self.relation_type,
        }

    @classmethod
    def from_dict(cls, value: dict) -> RecordRelation:
        doc = _record_dict(
            value, "record relation", cls.schema_version,
            {"id", "organization_id", "assessment_id", "source_id", "target_id", "relation_type"},
        )
        return cls(
            id=doc["id"], organization_id=doc["organization_id"],
            assessment_id=doc["assessment_id"], source_id=doc["source_id"],
            target_id=doc["target_id"], relation_type=doc["relation_type"],
        )


@dataclass(frozen=True)
class AssessmentOutcome:
    id: str
    organization_id: str
    assessment_id: str
    outcome: str
    summary: str
    source_record_ids: tuple[str, ...]
    recorded_at: float
    schema_version: ClassVar[str] = ASSESSMENT_OUTCOME_SCHEMA_VERSION
    _OUTCOMES: ClassVar[frozenset[str]] = frozenset(
        {"completed", "incomplete", "inconclusive", "blocked", "cancelled"}
    )

    def __post_init__(self) -> None:
        _stable_id(self.id, "outcome id")
        _stable_id(self.organization_id, "organization id")
        _stable_id(self.assessment_id, "assessment id")
        if self.outcome not in self._OUTCOMES:
            raise ValueError("unsupported assessment outcome")
        if self.summary:
            _text(self.summary, "outcome summary")
        object.__setattr__(
            self, "source_record_ids",
            _string_ids(self.source_record_ids, "outcome source record ids"),
        )
        if (
            isinstance(self.recorded_at, bool)
            or not isinstance(self.recorded_at, (int, float))
            or not math.isfinite(self.recorded_at)
            or self.recorded_at < 0
        ):
            raise ValueError("recorded_at must be a finite nonnegative timestamp")

    def validate_assessment(self, assessment: Assessment) -> None:
        if (
            not isinstance(assessment, Assessment)
            or assessment.id != self.assessment_id
            or assessment.organization_id != self.organization_id
        ):
            raise ValueError("outcome assessment or organization identity mismatch")

    def to_dict(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "organization_id": self.organization_id,
            "assessment_id": self.assessment_id,
            "outcome": self.outcome,
            "summary": self.summary,
            "source_record_ids": list(self.source_record_ids),
            "recorded_at": self.recorded_at,
        }

    @classmethod
    def from_dict(cls, value: dict) -> AssessmentOutcome:
        doc = _record_dict(
            value, "assessment outcome", cls.schema_version,
            {
                "id", "organization_id", "assessment_id", "outcome",
                "summary", "source_record_ids", "recorded_at",
            },
        )
        return cls(
            id=doc["id"], organization_id=doc["organization_id"],
            assessment_id=doc["assessment_id"], outcome=doc["outcome"],
            summary=doc.get("summary", ""),
            source_record_ids=tuple(doc.get("source_record_ids", ())),
            recorded_at=doc["recorded_at"],
        )


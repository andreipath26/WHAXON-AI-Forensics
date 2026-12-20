"""Frozen assessment provenance contracts; these records do not authenticate claims."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

RelationKind = Literal["supports", "contradicts", "context"]
OutcomeState = Literal["unresolved", "resolved"]
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,255}$")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_RELATIONS = frozenset({"supports", "contradicts", "context"})


def _identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"{field} must be a non-empty normalized identifier")
    return value


def _text(value: object, field: str, limit: int = 2048) -> str:
    if (not isinstance(value, str) or not value or value != value.strip()
            or len(value) > limit or any(
                ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF
                for c in value
            )):
        raise ValueError(f"{field} must be normalized non-empty text (max {limit})")
    return value


def _time(value: object, field: str) -> str:
    text = _text(value, field, 64)
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be ISO-8601") from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{field} must include a UTC offset")
    return dt.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _dict(value: object, label: str) -> dict:
    if not isinstance(value, dict) or any(not isinstance(k, str) for k in value):
        raise TypeError(f"{label} must be an object with string keys")
    return value


def _keys(value: dict, expected: set[str], label: str) -> None:
    if value.keys() != expected:
        raise ValueError(f"{label} fields must be exactly {sorted(expected)}")


def _unique_json_members(pairs: list[tuple[str, object]]) -> dict:
    """Reject ambiguous JSON objects, including nested duplicate members."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate member in provenance JSON")
        result[key] = value
    return result


def _reject_json_constant(_: str) -> object:
    # CPython accepts NaN and Infinity by default; neither is valid JSON.
    raise ValueError("non-finite number in provenance JSON")


class JSONRecord:
    """Canonical JSON serialization for record contracts."""
    def to_dict(self) -> dict:
        """Return the record's canonical JSON-compatible fields."""
        raise NotImplementedError

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, ensure_ascii=False,
                          separators=(",", ":"), allow_nan=False)

    @classmethod
    def _parse(cls, value: object) -> dict:
        if not isinstance(value, str):
            raise TypeError("JSON input must be text")
        try:
            return _dict(
                json.loads(value, object_pairs_hook=_unique_json_members,
                           parse_constant=_reject_json_constant),
                cls.__name__,
            )
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid {cls.__name__} JSON") from exc


@dataclass(frozen=True, slots=True)
class RecordReference(JSONRecord):
    record_type: str
    record_id: str
    assessment_id: str

    def __post_init__(self):
        if not isinstance(self.record_type, str) or not _KIND.fullmatch(self.record_type):
            raise ValueError("record_type must be lower snake_case")
        _identifier(self.record_id, "record_id")
        _identifier(self.assessment_id, "assessment_id")

    def to_dict(self):
        return {"record_type": self.record_type, "record_id": self.record_id,
                "assessment_id": self.assessment_id}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"record_type", "record_id", "assessment_id"}, cls.__name__)
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


@dataclass(frozen=True, slots=True)
class ArtifactHash(JSONRecord):
    sha256: str
    size_bytes: int

    def __post_init__(self):
        if not isinstance(self.sha256, str) or not _SHA256.fullmatch(self.sha256):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        if type(self.size_bytes) is not int or self.size_bytes < 0:
            raise ValueError("size_bytes must be a nonnegative integer")

    @classmethod
    def from_bytes(cls, content: bytes | bytearray | memoryview):
        if not isinstance(content, (bytes, bytearray, memoryview)):
            raise TypeError("content must be bytes-like")
        raw = bytes(content)
        return cls(hashlib.sha256(raw).hexdigest(), len(raw))

    def matches(self, content: bytes | bytearray | memoryview) -> bool:
        return self == self.from_bytes(content)

    def to_dict(self):
        return {"sha256": self.sha256, "size_bytes": self.size_bytes}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"sha256", "size_bytes"}, cls.__name__)
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


@dataclass(frozen=True, slots=True)
class SourceProvenance(JSONRecord):
    """Descriptive source/acquisition claims; actor and origin are not authenticated."""
    assessment_id: str
    source_type: str
    source_id: str
    acquired_at: str
    recorded_by: str
    source_ref: RecordReference | None = None
    source_hash: ArtifactHash | None = None
    source_version: str | None = None

    def __post_init__(self):
        _identifier(self.assessment_id, "assessment_id")
        if not isinstance(self.source_type, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", self.source_type):
            raise ValueError("source_type has invalid syntax")
        _identifier(self.source_id, "source_id")
        object.__setattr__(self, "acquired_at", _time(self.acquired_at, "acquired_at"))
        _text(self.recorded_by, "recorded_by", 256)
        if self.source_ref is not None:
            if not isinstance(self.source_ref, RecordReference):
                raise TypeError("source_ref must be a RecordReference")
            if self.source_ref.assessment_id != self.assessment_id:
                raise ValueError("source_ref must belong to the same assessment")
        if self.source_hash is not None and not isinstance(self.source_hash, ArtifactHash):
            raise TypeError("source_hash must be an ArtifactHash")
        if self.source_version is not None:
            _text(self.source_version, "source_version", 128)

    def to_dict(self):
        return {"assessment_id": self.assessment_id, "source_type": self.source_type,
                "source_id": self.source_id, "acquired_at": self.acquired_at,
                "recorded_by": self.recorded_by,
                "source_ref": self.source_ref.to_dict() if self.source_ref else None,
                "source_hash": self.source_hash.to_dict() if self.source_hash else None,
                "source_version": self.source_version}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"assessment_id", "source_type", "source_id", "acquired_at",
                     "recorded_by", "source_ref", "source_hash", "source_version"}, cls.__name__)
        data = dict(data)
        if data["source_ref"] is not None:
            data["source_ref"] = RecordReference.from_dict(data["source_ref"])
        if data["source_hash"] is not None:
            data["source_hash"] = ArtifactHash.from_dict(data["source_hash"])
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


@dataclass(frozen=True, slots=True)
class EvidenceReference(JSONRecord):
    evidence_id: str
    assessment_id: str
    source_ref: RecordReference
    provenance: SourceProvenance
    artifact_hash: ArtifactHash | None = None

    def __post_init__(self):
        _identifier(self.evidence_id, "evidence_id")
        _identifier(self.assessment_id, "assessment_id")
        if not isinstance(self.source_ref, RecordReference) or not isinstance(self.provenance, SourceProvenance):
            raise TypeError("source_ref and provenance must use their record types")
        if self.source_ref.assessment_id != self.assessment_id or self.provenance.assessment_id != self.assessment_id:
            raise ValueError("evidence references must belong to the same assessment")
        if self.artifact_hash is not None and not isinstance(self.artifact_hash, ArtifactHash):
            raise TypeError("artifact_hash must be an ArtifactHash")

    def as_record_reference(self):
        return RecordReference("evidence", self.evidence_id, self.assessment_id)

    def to_dict(self):
        return {"evidence_id": self.evidence_id, "assessment_id": self.assessment_id,
                "source_ref": self.source_ref.to_dict(), "provenance": self.provenance.to_dict(),
                "artifact_hash": self.artifact_hash.to_dict() if self.artifact_hash else None}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"evidence_id", "assessment_id", "source_ref", "provenance", "artifact_hash"}, cls.__name__)
        data = dict(data)
        data["source_ref"] = RecordReference.from_dict(data["source_ref"])
        data["provenance"] = SourceProvenance.from_dict(data["provenance"])
        if data["artifact_hash"] is not None:
            data["artifact_hash"] = ArtifactHash.from_dict(data["artifact_hash"])
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


@dataclass(frozen=True, slots=True)
class GraphRelation(JSONRecord):
    relation_id: str
    assessment_id: str
    source_ref: RecordReference
    relation: RelationKind
    target_ref: RecordReference
    recorded_at: str
    provenance: SourceProvenance

    def __post_init__(self):
        _identifier(self.relation_id, "relation_id")
        _identifier(self.assessment_id, "assessment_id")
        if self.relation not in _RELATIONS:
            raise ValueError("relation must be supports, contradicts, or context")
        if not isinstance(self.source_ref, RecordReference) or not isinstance(self.target_ref, RecordReference):
            raise TypeError("relation endpoints must be RecordReference values")
        if self.source_ref.assessment_id != self.assessment_id or self.target_ref.assessment_id != self.assessment_id:
            raise ValueError("relation endpoints must belong to the same assessment")
        if self.source_ref == self.target_ref:
            raise ValueError("self-relations are not allowed")
        if not isinstance(self.provenance, SourceProvenance) or self.provenance.assessment_id != self.assessment_id:
            raise ValueError("provenance must belong to the same assessment")
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))

    def to_dict(self):
        return {"relation_id": self.relation_id, "assessment_id": self.assessment_id,
                "source_ref": self.source_ref.to_dict(), "relation": self.relation,
                "target_ref": self.target_ref.to_dict(), "recorded_at": self.recorded_at,
                "provenance": self.provenance.to_dict()}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"relation_id", "assessment_id", "source_ref", "relation",
                     "target_ref", "recorded_at", "provenance"}, cls.__name__)
        data = dict(data)
        data["source_ref"] = RecordReference.from_dict(data["source_ref"])
        data["target_ref"] = RecordReference.from_dict(data["target_ref"])
        data["provenance"] = SourceProvenance.from_dict(data["provenance"])
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


@dataclass(frozen=True, slots=True)
class UnresolvedOutcomeRecord(JSONRecord):
    outcome_id: str
    assessment_id: str
    attempt_ref: RecordReference
    state: OutcomeState
    reason: str
    recorded_at: str
    recorded_by: str
    evidence_refs: tuple[EvidenceReference, ...] = ()
    resolved_at: str | None = None
    resolution_note: str | None = None

    def __post_init__(self):
        _identifier(self.outcome_id, "outcome_id")
        _identifier(self.assessment_id, "assessment_id")
        if not isinstance(self.attempt_ref, RecordReference) or self.attempt_ref.record_type != "attempt":
            raise ValueError("attempt_ref must reference an attempt")
        if self.attempt_ref.assessment_id != self.assessment_id:
            raise ValueError("attempt_ref must belong to the same assessment")
        if self.state not in ("unresolved", "resolved"):
            raise ValueError("state must be unresolved or resolved")
        _text(self.reason, "reason", 4000)
        object.__setattr__(self, "recorded_at", _time(self.recorded_at, "recorded_at"))
        _text(self.recorded_by, "recorded_by", 256)
        if not isinstance(self.evidence_refs, (tuple, list)):
            raise TypeError("evidence_refs must be a sequence")
        refs = tuple(self.evidence_refs)
        if any(not isinstance(ref, EvidenceReference) or ref.assessment_id != self.assessment_id for ref in refs):
            raise ValueError("evidence_refs must belong to the same assessment")
        if len({ref.evidence_id for ref in refs}) != len(refs):
            raise ValueError("duplicate evidence references")
        object.__setattr__(self, "evidence_refs", refs)
        if self.state == "unresolved":
            if self.resolved_at is not None or self.resolution_note is not None:
                raise ValueError("unresolved outcomes cannot include resolution fields")
        else:
            if self.resolved_at is None:
                raise ValueError("resolved outcomes require resolved_at")
            object.__setattr__(self, "resolved_at", _time(self.resolved_at, "resolved_at"))
            if self.resolution_note is not None:
                _text(self.resolution_note, "resolution_note", 4000)

    def to_dict(self):
        return {"outcome_id": self.outcome_id, "assessment_id": self.assessment_id,
                "attempt_ref": self.attempt_ref.to_dict(), "state": self.state,
                "reason": self.reason, "recorded_at": self.recorded_at,
                "recorded_by": self.recorded_by,
                "evidence_refs": [ref.to_dict() for ref in self.evidence_refs],
                "resolved_at": self.resolved_at, "resolution_note": self.resolution_note}

    @classmethod
    def from_dict(cls, value):
        data = _dict(value, cls.__name__)
        _keys(data, {"outcome_id", "assessment_id", "attempt_ref", "state", "reason",
                     "recorded_at", "recorded_by", "evidence_refs", "resolved_at",
                     "resolution_note"}, cls.__name__)
        data = dict(data)
        data["attempt_ref"] = RecordReference.from_dict(data["attempt_ref"])
        if not isinstance(data["evidence_refs"], list):
            raise TypeError("evidence_refs JSON value must be an array")
        data["evidence_refs"] = tuple(EvidenceReference.from_dict(ref) for ref in data["evidence_refs"])
        return cls(**data)

    @classmethod
    def from_json(cls, value):
        return cls.from_dict(cls._parse(value))


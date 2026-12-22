"""Source-backed onboarding records for provider/tool capabilities.

Onboarding is deliberately descriptive.  A record documents an upstream claim
and WHAXON's implementation and verification state; registering it never
installs a package, enables a provider, or grants execution authorization.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

SCHEMA_VERSION = "whaxon.capability-onboarding.v1"
_STATUSES = {"unknown", "planned", "partial", "verified", "not_applicable"}
_RISK_LEVELS = {"unknown", "low", "moderate", "high", "critical"}
_VALIDATION = {"unverified", "reviewed", "tested", "lab_verified", "production_verified"}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _text(value: Any, field_name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _tuple_strings(value: Iterable[str] | None, field_name: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        raise ValueError(f"{field_name} must be an array of strings")
    result = tuple(value)
    if any(not isinstance(item, str) or not item.strip() for item in result):
        raise ValueError(f"{field_name} must contain non-empty strings")
    if len(result) != len(set(result)):
        raise ValueError(f"{field_name} must contain unique values")
    return result


@dataclass(frozen=True)
class SourceReference:
    """A stable, reviewable pointer to the material supporting a claim."""

    url: str
    title: str = ""
    locator: str = ""
    retrieved_at: str = ""
    content_digest: str = ""

    def __post_init__(self) -> None:
        _text(self.url, "source.url")
        parsed = urlparse(self.url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("source.url must be an absolute http(s) URL")
        for name in ("title", "locator", "retrieved_at", "content_digest"):
            _text(getattr(self, name), f"source.{name}", allow_empty=True)

    def to_dict(self) -> dict[str, str]:
        return {
            "url": self.url,
            "title": self.title,
            "locator": self.locator,
            "retrieved_at": self.retrieved_at,
            "content_digest": self.content_digest,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> SourceReference:
        return cls(**dict(value))


@dataclass(frozen=True)
class UpstreamClaim:
    summary: str
    capabilities: tuple[str, ...] = ()
    version: str = ""
    sources: tuple[SourceReference, ...] = ()

    def __post_init__(self) -> None:
        _text(self.summary, "upstream_claim.summary")
        object.__setattr__(self, "capabilities", _tuple_strings(self.capabilities, "upstream_claim.capabilities"))
        object.__setattr__(self, "sources", tuple(self.sources))
        if not self.sources:
            raise ValueError("upstream_claim requires at least one source")
        if any(not isinstance(item, SourceReference) for item in self.sources):
            raise TypeError("upstream_claim.sources must contain SourceReference values")

    def to_dict(self) -> dict[str, Any]:
        return {"summary": self.summary, "capabilities": list(self.capabilities), "version": self.version,
                "sources": [item.to_dict() for item in self.sources]}


@dataclass(frozen=True)
class ImplementationStatus:
    summary: str
    status: str = "unknown"
    provider_id: str = ""
    capability_ids: tuple[str, ...] = ()
    evidence: tuple[SourceReference, ...] = ()

    def __post_init__(self) -> None:
        _text(self.summary, "implementation.summary")
        if self.status not in _STATUSES:
            raise ValueError(f"unsupported implementation status: {self.status}")
        object.__setattr__(self, "capability_ids", _tuple_strings(self.capability_ids, "implementation.capability_ids"))
        object.__setattr__(self, "evidence", tuple(self.evidence))
        if any(not isinstance(item, SourceReference) for item in self.evidence):
            raise TypeError("implementation.evidence must contain SourceReference values")

    def to_dict(self) -> dict[str, Any]:
        return {"summary": self.summary, "status": self.status, "provider_id": self.provider_id,
                "capability_ids": list(self.capability_ids), "evidence": [item.to_dict() for item in self.evidence]}


@dataclass(frozen=True)
class CapabilityRecord:
    capability_id: str
    name: str
    upstream_claim: UpstreamClaim
    implementation: ImplementationStatus
    verification: str = "unverified"
    authorization: str = "written authorization and active scope are required"
    license: str = "unknown"
    version: str = "unknown"
    maintenance: str = "unknown"
    platforms: tuple[str, ...] = ()
    risk: str = "unknown"
    notes: str = ""
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        for name in ("capability_id", "name", "authorization", "license", "version", "maintenance"):
            _text(getattr(self, name), name)
        if self.schema_version != SCHEMA_VERSION:
            raise ValueError(f"unsupported schema version: {self.schema_version}")
        if self.verification not in _VALIDATION:
            raise ValueError(f"unsupported verification status: {self.verification}")
        if self.risk not in _RISK_LEVELS:
            raise ValueError(f"unsupported risk level: {self.risk}")
        if not isinstance(self.upstream_claim, UpstreamClaim) or not isinstance(self.implementation, ImplementationStatus):
            raise TypeError("upstream_claim and implementation must be typed metadata")
        object.__setattr__(self, "platforms", _tuple_strings(self.platforms, "platforms"))
        _text(self.notes, "notes", allow_empty=True)

    def to_dict(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "capability_id": self.capability_id, "name": self.name,
                "upstream_claim": self.upstream_claim.to_dict(), "implementation": self.implementation.to_dict(),
                "verification": self.verification, "authorization": self.authorization, "license": self.license,
                "version": self.version, "maintenance": self.maintenance, "platforms": list(self.platforms),
                "risk": self.risk, "notes": self.notes}

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> CapabilityRecord:
        raw = dict(value)
        upstream = raw["upstream_claim"]
        implementation = raw["implementation"]
        raw["upstream_claim"] = UpstreamClaim(
            summary=upstream["summary"], capabilities=tuple(upstream.get("capabilities", ())),
            version=upstream.get("version", ""),
            sources=tuple(SourceReference.from_dict(item) for item in upstream.get("sources", ())),
        )
        raw["implementation"] = ImplementationStatus(
            summary=implementation["summary"], status=implementation.get("status", "unknown"),
            provider_id=implementation.get("provider_id", ""),
            capability_ids=tuple(implementation.get("capability_ids", ())),
            evidence=tuple(SourceReference.from_dict(item) for item in implementation.get("evidence", ())),
        )
        raw["platforms"] = tuple(raw.get("platforms", ()))
        return cls(**raw)

    @property
    def fingerprint(self) -> str:
        return _digest(self.to_dict())


@dataclass(frozen=True)
class DriftChange:
    capability_id: str
    kind: str
    fields: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {"capability_id": self.capability_id, "kind": self.kind, "fields": list(self.fields)}


@dataclass(frozen=True)
class DriftReport:
    baseline_digest: str
    candidate_digest: str
    changes: tuple[DriftChange, ...] = ()

    @property
    def has_drift(self) -> bool:
        return bool(self.changes)

    def to_dict(self) -> dict[str, Any]:
        return {"baseline_digest": self.baseline_digest, "candidate_digest": self.candidate_digest,
                "has_drift": self.has_drift, "changes": [item.to_dict() for item in self.changes]}


class CapabilityRegistry:
    """Deterministic, descriptive registry; it has no installation side effects."""

    def __init__(self, records: Iterable[CapabilityRecord] = ()) -> None:
        self._records: dict[str, CapabilityRecord] = {}
        for record in records:
            self.register(record)

    def register(self, record: CapabilityRecord) -> CapabilityRecord:
        if not isinstance(record, CapabilityRecord):
            raise TypeError("record must be a CapabilityRecord")
        existing = self._records.get(record.capability_id)
        if existing is not None and existing.fingerprint != record.fingerprint:
            raise ValueError(f"capability id is immutable in this registry: {record.capability_id}")
        self._records[record.capability_id] = record
        return record

    def get(self, capability_id: str) -> CapabilityRecord | None:
        return self._records.get(capability_id)

    def list(self) -> tuple[CapabilityRecord, ...]:
        return tuple(self._records[key] for key in sorted(self._records))

    @property
    def digest(self) -> str:
        return _digest([record.to_dict() for record in self.list()])

    def report_drift(self, candidate: Iterable[CapabilityRecord] | CapabilityRegistry) -> DriftReport:
        candidate_records = candidate.list() if isinstance(candidate, CapabilityRegistry) else tuple(candidate)
        candidate_map = {item.capability_id: item for item in candidate_records}
        if len(candidate_map) != len(candidate_records) or any(not isinstance(item, CapabilityRecord) for item in candidate_records):
            raise TypeError("candidate must contain unique CapabilityRecord values")
        changes: list[DriftChange] = []
        for capability_id in sorted(set(self._records) | set(candidate_map)):
            before, after = self._records.get(capability_id), candidate_map.get(capability_id)
            if before is None:
                changes.append(DriftChange(capability_id, "added"))
            elif after is None:
                changes.append(DriftChange(capability_id, "removed"))
            elif before.fingerprint != after.fingerprint:
                fields = tuple(sorted(key for key in before.to_dict() if before.to_dict()[key] != after.to_dict()[key]))
                changes.append(DriftChange(capability_id, "changed", fields))
        return DriftReport(self.digest, _digest([item.to_dict() for item in sorted(candidate_records, key=lambda x: x.capability_id)]), tuple(changes))

    def install(self, *_: Any, **__: Any) -> None:
        raise RuntimeError("capability onboarding never installs packages")

    def activate(self, *_: Any, **__: Any) -> None:
        raise RuntimeError("capability onboarding never activates providers")


CapabilityOnboardingRegistry = CapabilityRegistry

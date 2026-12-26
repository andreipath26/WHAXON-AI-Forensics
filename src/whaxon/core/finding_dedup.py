"""Stable finding fingerprints (A132) and deduplication pools (A133)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .findings import Finding

_SEVERITY_RANK: dict[str, int] = {
    "info": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}

_VOLATILE_DATA_KEYS = frozenset({
    "timestamp",
    "seen_at",
    "created_at",
    "updated_at",
    "job_id",
    "run_id",
    "attempt_id",
    "scan_id",
    "duration_ms",
})

_IDENTITY_DATA_KEYS = (
    "target",
    "host",
    "ip",
    "url",
    "uri",
    "path",
    "location",
    "port",
    "protocol",
    "service",
    "parameter",
    "param",
    "rule_id",
    "template_id",
    "cve",
    "title",
    "name",
)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.strip().split())
    if isinstance(value, Mapping):
        return {
            str(k): _normalize_value(v)
            for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))
            if str(k) not in _VOLATILE_DATA_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_value(item) for item in value]
    return value


def _extract_fields(finding: Finding | Mapping[str, Any]) -> tuple[str, str, str, dict[str, Any]]:
    if isinstance(finding, Finding):
        kind = finding.kind
        severity = finding.severity
        source = finding.source
        cwe = finding.cwe
        data = dict(finding.data or {})
    else:
        kind = str(finding.get("kind", ""))
        severity = str(finding.get("severity", "info"))
        source = str(finding.get("source", ""))
        cwe = str(finding.get("cwe", ""))
        raw_data = finding.get("data")
        data = dict(raw_data) if isinstance(raw_data, Mapping) else {}
    return kind.strip().lower(), severity.strip().lower(), source.strip().lower(), {
        "cwe": cwe.strip().upper(),
        "data": data,
    }


def finding_fingerprint(
    finding: Finding | Mapping[str, Any],
    *,
    include_source: bool = False,
) -> str:
    """Compute a stable SHA-256 fingerprint for a Finding or finding dict."""
    kind, _severity, source, extra = _extract_fields(finding)
    data = extra["data"]

    identity: dict[str, Any] = {}
    for key in _IDENTITY_DATA_KEYS:
        if key in data and data[key] not in (None, "", [], {}):
            identity[key] = _normalize_value(data[key])

    if not identity:
        identity = _normalize_value(data)

    payload: dict[str, Any] = {
        "kind": kind,
        "cwe": extra["cwe"],
        "identity": identity,
    }
    if include_source:
        payload["source"] = source

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class DeduplicationResult:
    unique_findings: list[Finding]
    duplicate_count: int
    total_seen: int
    sources_by_fingerprint: dict[str, tuple[str, ...]]


@dataclass
class FindingDeduplicationPool:
    """Stateful deduplication pool retaining highest-severity representatives."""

    include_source: bool = False
    _representatives: dict[str, Finding] = field(default_factory=dict)
    _sources: dict[str, list[str]] = field(default_factory=dict)
    _order: list[str] = field(default_factory=list)
    total_seen: int = 0
    duplicate_count: int = 0

    def add(self, finding: Finding) -> tuple[bool, str]:
        """Add a finding to the pool; returns (is_new, fingerprint)."""
        self.total_seen += 1
        fp = finding_fingerprint(finding, include_source=self.include_source)
        src = finding.source.strip()
        if fp not in self._representatives:
            self._representatives[fp] = finding
            self._sources[fp] = [src] if src else []
            self._order.append(fp)
            return True, fp

        self.duplicate_count += 1
        if src and src not in self._sources[fp]:
            self._sources[fp].append(src)

        existing = self._representatives[fp]
        if _SEVERITY_RANK.get(finding.severity.lower(), 0) > _SEVERITY_RANK.get(
            existing.severity.lower(), 0
        ):
            self._representatives[fp] = finding
        return False, fp

    def add_many(self, findings: Iterable[Finding]) -> DeduplicationResult:
        for finding in findings:
            self.add(finding)
        return self.snapshot()

    def snapshot(self) -> DeduplicationResult:
        return DeduplicationResult(
            unique_findings=[self._representatives[fp] for fp in self._order],
            duplicate_count=self.duplicate_count,
            total_seen=self.total_seen,
            sources_by_fingerprint={
                fp: tuple(self._sources[fp]) for fp in self._order
            },
        )


def deduplicate_findings(
    findings: Iterable[Finding],
    *,
    include_source: bool = False,
) -> DeduplicationResult:
    """Deduplicate an iterable of Finding objects in deterministic order."""
    return FindingDeduplicationPool(include_source=include_source).add_many(findings)

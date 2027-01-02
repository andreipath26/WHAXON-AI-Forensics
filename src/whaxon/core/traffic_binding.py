"""Traffic evidence binding & inspection (A094, A095)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from .traffic_store import TrafficRecord


@dataclass(frozen=True)
class TrafficEvidenceBinding:
    record_id: str
    evidence_sha256: str
    method: str
    url: str
    status_code: int
    assessment_id: str = ""


def _binding_digest(record: TrafficRecord) -> str:
    if not isinstance(record, TrafficRecord):
        raise TypeError("record must be a TrafficRecord")
    for value, label in (
        (record.record_id, "record_id"),
        (record.assessment_id, "assessment_id"),
        (record.method, "method"),
        (record.url, "url"),
        (record.host, "host"),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be non-empty text")
    if not isinstance(record.status_code, int) or isinstance(record.status_code, bool):
        raise ValueError("status_code must be an integer")
    if not isinstance(record.req_body, bytes) or not isinstance(record.resp_body, bytes):
        raise TypeError("traffic bodies must be bytes")
    canonical = json.dumps(
        {
            "record_id": record.record_id,
            "assessment_id": record.assessment_id,
            "method": record.method,
            "url": record.url,
            "host": record.host,
            "status_code": record.status_code,
            "req_headers": record.req_headers,
            "resp_headers": record.resp_headers,
            "captured_at": record.captured_at,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical + record.req_body + record.resp_body).hexdigest()


def bind_traffic_to_evidence(record: TrafficRecord) -> TrafficEvidenceBinding:
    """Compute a deterministic SHA-256 binding for a captured TrafficRecord."""
    if not isinstance(record, TrafficRecord):
        raise TypeError("record must be a TrafficRecord")
    return TrafficEvidenceBinding(
        record_id=record.record_id,
        evidence_sha256=_binding_digest(record),
        method=record.method,
        url=record.url,
        status_code=record.status_code,
        assessment_id=record.assessment_id,
    )


def verify_traffic_binding(record: TrafficRecord, binding: Mapping[str, object] | TrafficEvidenceBinding) -> bool:
    """Verify a binding and reject cross-assessment or metadata substitution."""
    if isinstance(binding, TrafficEvidenceBinding):
        payload = binding
    elif isinstance(binding, Mapping):
        try:
            record_id = binding["record_id"]
            evidence_sha256 = binding["evidence_sha256"]
            method = binding["method"]
            url = binding["url"]
            status_code = binding["status_code"]
            assessment_id = binding.get("assessment_id", "")
            if (
                not isinstance(record_id, str)
                or not isinstance(evidence_sha256, str)
                or not isinstance(method, str)
                or not isinstance(url, str)
                or not isinstance(status_code, int)
                or isinstance(status_code, bool)
                or not isinstance(assessment_id, str)
            ):
                return False
            payload = TrafficEvidenceBinding(
                record_id=record_id,
                evidence_sha256=evidence_sha256,
                method=method,
                url=url,
                status_code=status_code,
                assessment_id=assessment_id,
            )
        except (KeyError, TypeError, ValueError):
            return False
    else:
        return False
    return (
        payload.record_id == record.record_id
        and payload.assessment_id == record.assessment_id
        and payload.method == record.method
        and payload.url == record.url
        and payload.status_code == record.status_code
        and payload.evidence_sha256 == _binding_digest(record)
    )

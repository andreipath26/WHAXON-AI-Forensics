"""Traffic evidence binding & inspection (A094, A095)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from .traffic_store import TrafficRecord


@dataclass(frozen=True)
class TrafficEvidenceBinding:
    record_id: str
    evidence_sha256: str
    method: str
    url: str
    status_code: int


def bind_traffic_to_evidence(record: TrafficRecord) -> TrafficEvidenceBinding:
    """Compute a deterministic SHA-256 binding for a captured TrafficRecord."""
    canonical = json.dumps(
        {
            "record_id": record.record_id,
            "method": record.method,
            "url": record.url,
            "status_code": record.status_code,
            "req_headers": record.req_headers,
            "resp_headers": record.resp_headers,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(canonical + record.req_body + record.resp_body).hexdigest()
    return TrafficEvidenceBinding(
        record_id=record.record_id,
        evidence_sha256=digest,
        method=record.method,
        url=record.url,
        status_code=record.status_code,
    )

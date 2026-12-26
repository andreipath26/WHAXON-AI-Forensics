"""Traffic evidence inspection interface model (A109)."""
from __future__ import annotations

from typing import Any

from .finding_traffic_links import FindingTrafficLinkStore
from .traffic_binding import bind_traffic_to_evidence
from .traffic_store import TrafficRecord


def build_traffic_inspection_view(
    record: TrafficRecord,
    *,
    links: FindingTrafficLinkStore | None = None,
    finding_id: str | None = None,
    max_body_preview: int = 2000,
) -> dict[str, Any]:
    """Assemble a redacted, SHA-256-bound traffic inspection view for UI/API (A109)."""
    binding = bind_traffic_to_evidence(record)
    linked = links.traffic_for_finding(finding_id) if (links and finding_id) else []
    return {
        "record_id": record.record_id,
        "assessment_id": record.assessment_id,
        "method": record.method,
        "url": record.url,
        "status_code": record.status_code,
        "evidence_sha256": binding.evidence_sha256,
        "req_headers": record.req_headers,
        "resp_headers": record.resp_headers,
        "req_body_preview": record.req_body.decode("utf-8", errors="replace")[:max_body_preview],
        "resp_body_preview": record.resp_body.decode("utf-8", errors="replace")[:max_body_preview],
        "linked_traffic": linked,
    }

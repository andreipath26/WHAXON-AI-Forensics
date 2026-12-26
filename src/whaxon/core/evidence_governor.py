"""Integrated traffic/evidence governance for capture, redaction, sealing and references."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .evidence_export import export_redacted_evidence_bundle
from .traffic_store import TrafficRecord, TrafficStore


@dataclass(frozen=True)
class EvidenceReference:
    record_id: str
    assessment_id: str
    sha256: str | None = None


class EvidenceGovernor:
    """Single evidence composition point with no execution authority."""

    def __init__(self, *, traffic: TrafficStore) -> None:
        self.traffic = traffic

    def capture_http(self, **kwargs: Any) -> TrafficRecord:
        return self.traffic.capture(**kwargs)

    def search_http(self, **kwargs: Any) -> list[TrafficRecord]:
        return self.traffic.search(**kwargs)

    def inspect_http(self, record_id: str) -> TrafficRecord:
        record = self.traffic.get(record_id)
        if record is None:
            raise KeyError(f"traffic record not found: {record_id}")
        return record

    def export_records(
        self,
        *,
        assessment_id: str,
        records: list[dict[str, Any]],
        output_path: str | Path,
    ) -> dict[str, Any]:
        return export_redacted_evidence_bundle(
            assessment_id=assessment_id,
            records=records,
            output_path=output_path,
        )

    def reference(self, record: TrafficRecord) -> EvidenceReference:
        return EvidenceReference(
            record_id=record.record_id,
            assessment_id=record.assessment_id,
        )

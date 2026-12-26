from __future__ import annotations

from pathlib import Path

from whaxon.core.evidence_governor import EvidenceGovernor
from whaxon.core.traffic_store import TrafficStore


def test_evidence_governor_captures_searches_inspects_and_exports(tmp_path: Path) -> None:
    store = TrafficStore(tmp_path / "traffic.db")
    gov = EvidenceGovernor(traffic=store)
    record = gov.capture_http(
        assessment_id="assessment-1",
        method="GET",
        url="https://example.test/login",
        status_code=200,
        req_headers={"Authorization": "secret"},
        resp_headers={"Content-Type": "text/plain"},
        resp_body=b"ok",
    )
    assert gov.search_http(host="example.test")[0].record_id == record.record_id
    assert gov.inspect_http(record.record_id).req_headers["Authorization"] == "[REDACTED]"
    ref = gov.reference(record)
    assert ref.assessment_id == "assessment-1"
    output = gov.export_records(
        assessment_id="assessment-1",
        records=[{"record_id": record.record_id, "token": "secret"}],
        output_path=tmp_path / "bundle.json",
    )
    assert Path(output["path"]).exists()
    assert output["sha256"]

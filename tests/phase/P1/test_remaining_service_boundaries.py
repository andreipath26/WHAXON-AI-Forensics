from __future__ import annotations

import hashlib
import json

import pytest

from whaxon.core.assessment_store import AssessmentStore
from whaxon.core.report_readiness import evaluate_report_readiness
from whaxon.core.traffic_binding import bind_traffic_to_evidence, verify_traffic_binding
from whaxon.core.traffic_store import TrafficRecord


def _record(assessment_id: str = "assessment-a") -> TrafficRecord:
    return TrafficRecord(
        record_id="traffic-1", assessment_id=assessment_id, method="GET",
        url="https://example.test/path", host="example.test", status_code=200,
        req_headers={"Accept": "application/json"},
        resp_headers={"Content-Type": "application/json"},
        req_body=b'{"ok":true}', resp_body=b'{"result":"clean"}',
        captured_at=1700000000.0,
    )


def test_traffic_binding_covers_assessment_identity_and_rejects_substitution():
    record = _record()
    binding = bind_traffic_to_evidence(record)
    assert binding.assessment_id == "assessment-a"
    assert verify_traffic_binding(record, binding)
    assert not verify_traffic_binding(_record("assessment-b"), binding)


def test_traffic_binding_rejects_malformed_records():
    with pytest.raises(TypeError, match="TrafficRecord"):
        bind_traffic_to_evidence(object())
    record = _record()
    with pytest.raises(ValueError, match="record_id"):
        bind_traffic_to_evidence(
            TrafficRecord("", record.assessment_id, record.method, record.url, record.host,
                          record.status_code, record.req_headers, record.resp_headers,
                          record.req_body, record.resp_body, record.captured_at)
        )


def test_report_readiness_rejects_duplicate_and_traversal_references():
    with pytest.raises(ValueError, match="unique"):
        evaluate_report_readiness(unresolved_uncertain_attempts=0,
                                  missing_evidence_refs=["evidence-1", "evidence-1"],
                                  coverage_omissions_disclosed=True)
    with pytest.raises(ValueError, match="traversal-free"):
        evaluate_report_readiness(unresolved_uncertain_attempts=0,
                                  missing_evidence_refs=["../secret"],
                                  coverage_omissions_disclosed=True)


def test_report_readiness_blocks_only_on_normalized_missing_references():
    result = evaluate_report_readiness(
        unresolved_uncertain_attempts=0,
        missing_evidence_refs=[" evidence-1 "],
        coverage_omissions_disclosed=True,
    )
    assert result["ready"] is False
    assert result["blockers"] == ["1 missing evidence reference(s)"]


def test_snapshot_verification_requires_shape_and_digest():
    document = {"schema_version": "whaxon.assessment-snapshot.v1",
        "assessment": {"id": "assessment-1", "organization_id": "org-1",
                       "name": "Assessment", "owner_id": "owner-1"}}
    for key in ("assets", "asset_events", "records", "relations", "evidence_refs",
                "outcomes", "outcome_events", "events", "lessons", "lesson_events",
                "lesson_evaluations", "inventory_syncs", "inventory_asset_sources"):
        document[key] = []
    digest = hashlib.sha256(json.dumps(document, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    assert AssessmentStore.verify_snapshot(document, digest)
    assert not AssessmentStore.verify_snapshot({**document, "records": {}}, digest)

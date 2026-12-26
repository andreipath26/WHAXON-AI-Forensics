"""Tests for Batch 10 items 11-16: upload validator, traffic binding, HAR, links, atomic evidence, redactor."""
from __future__ import annotations

import pytest

from whaxon.core.atomic_evidence import find_missing_evidence_refs, write_evidence_atomic
from whaxon.core.finding_traffic_links import FindingTrafficLinkStore
from whaxon.core.har_codec import export_har_document, parse_har_entries
from whaxon.core.redactor import redact_mapping
from whaxon.core.traffic_binding import bind_traffic_to_evidence
from whaxon.core.traffic_store import TrafficRecord
from whaxon.core.upload_validator import UploadValidationError, validate_upload


def test_uploads_har_redactor_links_and_atomic_evidence(tmp_path) -> None:
    ok = validate_upload("scan.json", b'{"a":1}')
    assert ok.extension == ".json"
    with pytest.raises(UploadValidationError, match="unsupported upload extension"):
        validate_upload("evil.exe", b"MZ")
    with pytest.raises(UploadValidationError, match="PNG magic"):
        validate_upload("fake.png", b"not-a-png")

    rec = TrafficRecord(
        record_id="tr-1",
        assessment_id="a-1",
        method="GET",
        url="https://app.test/",
        host="app.test",
        status_code=200,
        req_headers={},
        resp_headers={},
        req_body=b"",
        resp_body=b"ok",
        captured_at=1.0,
    )
    binding = bind_traffic_to_evidence(rec)
    assert len(binding.evidence_sha256) == 64

    har_json = export_har_document([{"request": {"headers": [{"Authorization": "Bearer secret"}]}}])
    parsed = parse_har_entries(har_json)
    assert parsed[0]["request"]["headers"][0]["Authorization"] == "[REDACTED]"

    redacted = redact_mapping({"token": "abc", "note": "Bearer xyz123"})
    assert redacted["token"] == "[REDACTED]"
    assert "xyz123" not in redacted["note"]

    links = FindingTrafficLinkStore(tmp_path / "links.db")
    links.link(finding_id="f-1", traffic_record_id="tr-1")
    assert links.traffic_for_finding("f-1")[0]["traffic_record_id"] == "tr-1"

    ev_dir = tmp_path / "ev"
    digest = write_evidence_atomic(ev_dir / "proof.txt", b"proof")
    assert len(digest) == 64
    assert find_missing_evidence_refs(ev_dir, ["proof.txt", "missing.txt"]) == ["missing.txt"]

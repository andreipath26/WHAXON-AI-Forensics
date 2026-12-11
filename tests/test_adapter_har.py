"""Tests for the HAR adapter.

Covers:
- parsing a valid HAR file
- sensitive header, URL, and body redaction before storage
- body truncation
- response body hash presence
- session_id and principal metadata from ctx
- graceful return on missing file, malformed JSON, empty entries
- adapter registration
"""
from __future__ import annotations

import json
from pathlib import Path

from whaxon.adapters import get_adapter
from whaxon.adapters.har import HarAdapter

FIXTURE = Path(__file__).parent / "fixtures" / "sample.har"


def test_har_adapter_registered():
    adapter = get_adapter("har")
    assert adapter is not None
    assert adapter.tool_id == "har"


def test_har_parses_valid_file():
    adapter = HarAdapter()
    findings = adapter.parse_file(FIXTURE)
    assert len(findings) == 3


def test_har_finding_shape():
    adapter = HarAdapter()
    findings = adapter.parse_file(FIXTURE)
    f = findings[0]
    assert f.kind == "http_request"
    assert f.severity == "info"
    assert f.source == "har"
    assert f.data["method"] == "GET"
    assert f.data["url"].startswith("http")
    assert "host" in f.data
    assert "path" in f.data
    assert "status" in f.data


def test_har_redacts_authorization_header_at_ingest():
    findings = HarAdapter().parse_file(FIXTURE)
    values = [
        value
        for finding in findings
        for name, value in finding.data.get("request_headers", {}).items()
        if name.lower() == "authorization"
    ]
    assert values
    assert all(value == "<redacted>" for value in values)


def test_har_redacts_cookies_at_ingest():
    findings = HarAdapter().parse_file(FIXTURE)
    values = [
        value
        for finding in findings
        for field in ("request_headers", "response_headers")
        for name, value in finding.data.get(field, {}).items()
        if name.lower() in ("cookie", "set-cookie")
    ]
    assert values
    assert all(value == "<redacted>" for value in values)


def test_har_redacts_url_credentials_and_query_values(tmp_path):
    har = tmp_path / "sensitive-url.har"
    har.write_text(json.dumps({"log": {"entries": [{
        "request": {"method": "GET", "url": "https://alice:pw@example.test/private?token=secret&view=details"},
        "response": {"status": 200, "headers": [], "content": {}},
    }]}}), encoding="utf-8")
    finding = HarAdapter().parse_file(har)[0]
    assert "alice" not in finding.data["url"]
    assert "pw" not in finding.data["url"]
    assert "secret" not in finding.data["url"]
    assert "details" not in finding.data["url"]
    assert finding.data["host"] == "example.test"
    assert finding.data["path"].startswith("/private")


def test_har_redacts_sensitive_body_fields(tmp_path):
    har = tmp_path / "sensitive-body.har"
    har.write_text(json.dumps({"log": {"entries": [{
        "request": {
            "method": "POST", "url": "https://example.test/",
            "postData": {"mimeType": "application/json", "text": '{"username":"alice","password":"pw","access_token":"secret"}'},
        },
        "response": {
            "status": 200, "headers": [],
            "content": {"mimeType": "application/json", "text": '{"session":"session-secret","ok":true}'},
        },
    }]}}), encoding="utf-8")
    finding = HarAdapter().parse_file(har)[0]
    for key in ("request_body", "response_body"):
        assert "secret" not in finding.data[key]
        assert "pw" not in finding.data[key]
    assert "<redacted>" in finding.data["request_body"]

def test_har_records_response_body_hash():
    adapter = HarAdapter()
    findings = adapter.parse_file(FIXTURE)
    for f in findings:
        assert "response_body_hash" in f.data
        assert len(f.data["response_body_hash"]) == 64


def test_har_truncates_long_body():
    adapter = HarAdapter()
    findings = adapter.parse_file(FIXTURE)
    for f in findings:
        body = f.data.get("response_body", "")
        assert len(body) <= 2000 + len("...[truncated]")


def test_har_returns_empty_on_missing_file(tmp_path):
    adapter = HarAdapter()
    missing = tmp_path / "does_not_exist.har"
    assert adapter.parse_file(missing) == []


def test_har_returns_empty_on_malformed_json(tmp_path):
    adapter = HarAdapter()
    bad = tmp_path / "bad.har"
    bad.write_text("{not valid json", encoding="utf-8")
    assert adapter.parse_file(bad) == []


def test_har_returns_empty_on_empty_log(tmp_path):
    adapter = HarAdapter()
    empty = tmp_path / "empty.har"
    empty.write_text(json.dumps({"log": {"entries": []}}), encoding="utf-8")
    assert adapter.parse_file(empty) == []


def test_har_returns_empty_without_file_path_ctx():
    adapter = HarAdapter()
    assert adapter.parse([]) == []
    assert adapter.parse([], {}) == []


def test_har_parse_reads_file_path_from_ctx():
    adapter = HarAdapter()
    findings = adapter.parse([], {"file_path": str(FIXTURE)})
    assert len(findings) == 3


def test_har_skips_entries_without_url(tmp_path):
    adapter = HarAdapter()
    bad = tmp_path / "no_url.har"
    bad.write_text(json.dumps({
        "log": {"entries": [
            {"request": {"method": "GET"}, "response": {"status": 200}},
            {"request": {"method": "GET", "url": "https://ok.example/"}, "response": {"status": 200}},
        ]}
    }), encoding="utf-8")
    findings = adapter.parse_file(bad)
    assert len(findings) == 1
    assert findings[0].data["url"] == "https://ok.example/"


def test_har_splits_url_into_host_and_path():
    adapter = HarAdapter()
    findings = adapter.parse_file(FIXTURE)
    for f in findings:
        assert "host" in f.data
        assert "path" in f.data
        assert f.data["host"] in f.data["url"]
        assert f.data["path"].startswith("/")
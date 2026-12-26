"""Tests for integrated HTTP traffic capture, compression, streaming, and search."""
from __future__ import annotations

from whaxon.core.traffic_store import TrafficStore


def test_traffic_capture_compression_redaction_and_search(tmp_path) -> None:
    streamed: list[str] = []
    store = TrafficStore(tmp_path / "traffic.db")
    store.subscribe(lambda rec: streamed.append(rec.record_id))

    rec = store.capture(
        assessment_id="assess-1",
        method="post",
        url="https://app.example.com/api/login",
        status_code=200,
        req_headers={"Authorization": "Bearer secret", "Content-Type": "application/json"},
        resp_headers={"Set-Cookie": "sid=abc", "Server": "nginx"},
        req_body=b'{"user":"alice"}',
        resp_body=b'{"ok":true}' * 20,
    )
    assert streamed == [rec.record_id]
    assert rec.req_headers["Authorization"] == "[REDACTED]"
    assert rec.resp_headers["Set-Cookie"] == "[REDACTED]"

    hits = store.search(host="app.example.com", method="POST", status_code=200, url_contains="/api/")
    assert len(hits) == 1
    assert hits[0].req_body == b'{"user":"alice"}'
    assert hits[0].resp_body == b'{"ok":true}' * 20

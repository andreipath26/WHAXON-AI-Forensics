"""P1 regression coverage for durable traffic redaction."""
from __future__ import annotations

from whaxon.core.traffic_store import TrafficStore


def test_traffic_store_redacts_url_headers_and_textual_bodies_before_persisting(tmp_path):
    store = TrafficStore(tmp_path / "traffic.db")
    record = store.capture(
        assessment_id="assessment-1",
        method="POST",
        url="https://app.example.test/login?token=secret-token&user=alice",
        status_code=200,
        req_headers={"sessionid": "sid-secret", "Content-Type": "application/json"},
        resp_headers={"accessToken": "response-secret"},
        req_body=b'{"accessToken":"request-secret","user":"alice"}',
        resp_body=b'Bearer response-secret',
    )

    assert "secret-token" not in record.url
    assert "alice" not in record.url
    assert record.req_headers["sessionid"] == "[REDACTED]"
    assert record.resp_headers["accessToken"] == "[REDACTED]"
    assert b"request-secret" not in record.req_body
    assert b"response-secret" not in record.resp_body

    persisted = store.get(record.record_id)
    assert persisted is not None
    assert persisted.url == record.url
    assert persisted.req_body == record.req_body
    assert persisted.resp_body == record.resp_body


def test_traffic_store_preserves_binary_bodies(tmp_path):
    store = TrafficStore(tmp_path / "traffic.db")
    binary = bytes([0, 159, 146, 150])
    record = store.capture(
        assessment_id="assessment-1",
        method="PUT",
        url="https://app.example.test/upload",
        status_code=201,
        req_body=binary,
        resp_body=binary,
    )

    assert record.req_body == binary
    assert record.resp_body == binary


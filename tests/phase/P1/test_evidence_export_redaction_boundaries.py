"""P1 regression coverage for defense-in-depth evidence export redaction."""
from __future__ import annotations

import json

from whaxon.core.evidence_export import export_redacted_evidence_bundle


def test_export_redacts_compact_keys_and_standard_jwt_text(tmp_path):
    output = tmp_path / "export.json"
    export_redacted_evidence_bundle(
        assessment_id="assessment-1",
        records=[{
            "request": {
                "sessionid": "sid-secret",
                "accessToken": "access-secret",
                "note": "captured eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signature-value",
            },
        }],
        output_path=output,
    )

    exported = json.loads(output.read_text(encoding="utf-8"))
    request = exported["records"][0]["request"]
    assert request["sessionid"] == "[REDACTED]"
    assert request["accessToken"] == "[REDACTED]"
    assert "eyJhbGciOiJIUzI1NiJ9" not in request["note"]


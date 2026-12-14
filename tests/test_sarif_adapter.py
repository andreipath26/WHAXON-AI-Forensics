from __future__ import annotations

import json

import pytest

from whaxon.core.sarif import parse_sarif_document


def _doc(result: dict) -> dict:
    return {
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {
                "name": "Scanner",
                "rules": [{
                    "id": "RULE-1",
                    "shortDescription": {"text": "unsafe API"},
                    "properties": {"security-severity": "8.2"},
                }],
            }},
            "results": [result],
        }],
    }


def test_sarif_preserves_rule_location_and_provenance():
    findings = parse_sarif_document(_doc({
        "ruleId": "RULE-1",
        "level": "warning",
        "message": {"text": "Unsafe route"},
        "locations": [{"physicalLocation": {
            "artifactLocation": {"uri": "src/api.py"},
            "region": {"startLine": 12, "startColumn": 4},
        }}],
    }))
    assert len(findings) == 1
    finding = findings[0]
    assert finding.severity == "high"
    assert finding.data["external_tool"] == "Scanner"
    assert finding.data["rule_id"] == "RULE-1"
    assert finding.data["location"] == {"uri": "src/api.py", "line": 12, "column": 4}
    assert finding.data["imported_unverified"] is True


@pytest.mark.parametrize("uri", ["/etc/passwd", "../secret.txt", "src/../../secret", "https://evil.test/file"])
def test_sarif_rejects_unsafe_or_remote_locations(uri):
    finding = parse_sarif_document(_doc({
        "ruleId": "RULE-1",
        "message": {"text": "issue"},
        "locations": [{"physicalLocation": {"artifactLocation": {"uri": uri}}}],
    }))[0]
    assert finding.data["location"]["uri"] == ""


def test_sarif_redacts_secrets_and_uses_stable_fingerprint():
    result = {
        "ruleId": "RULE-1",
        "message": {"text": "token=abc123 Authorization: Bearer secret"},
        "partialFingerprints": {"primaryLocationLineHash": "upstream-hash"},
    }
    one = parse_sarif_document(_doc(result))[0]
    two = parse_sarif_document(_doc(result))[0]
    assert "abc123" not in one.data["message"]
    assert "secret" not in one.data["message"]
    assert one.data["fingerprint"] == two.data["fingerprint"] == "upstream-hash"


def test_sarif_rejects_unsupported_versions_and_oversized_input():
    with pytest.raises(ValueError, match="version"):
        parse_sarif_document({"version": "2.0.0", "runs": []})
    with pytest.raises(ValueError, match="size"):
        parse_sarif_document(b" " * (32 * 1024 * 1024 + 1))


def test_sarif_rejects_invalid_json():
    with pytest.raises(ValueError, match="JSON"):
        parse_sarif_document("{")

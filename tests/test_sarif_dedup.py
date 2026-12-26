"""Tests for SARIF deduplication (A121)."""
from __future__ import annotations

from whaxon.core.sarif import parse_sarif_document


def test_parse_sarif_document_deduplicate_flag() -> None:
    doc = {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "semgrep"}},
                "results": [
                    {
                        "ruleId": "python.sqli",
                        "level": "warning",
                        "message": {"text": "SQL injection"},
                        "locations": [
                            {"physicalLocation": {"artifactLocation": {"uri": "app/db.py"}, "region": {"startLine": 12}}}
                        ],
                    },
                    {
                        "ruleId": "python.sqli",
                        "level": "error",
                        "message": {"text": "SQL injection"},
                        "locations": [
                            {"physicalLocation": {"artifactLocation": {"uri": "app/db.py"}, "region": {"startLine": 12}}}
                        ],
                    },
                ],
            }
        ],
    }
    raw_findings = parse_sarif_document(doc)
    assert len(raw_findings) == 2

    deduped = parse_sarif_document(doc, deduplicate=True)
    assert len(deduped) == 1
    assert deduped[0].severity == "high"

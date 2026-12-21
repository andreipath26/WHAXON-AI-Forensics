"""Fail-closed contract for the G07 installation/deployment evidence record."""
from __future__ import annotations

import json
from pathlib import Path


MANIFEST = Path(__file__).parents[1] / "docs" / "ENGINE_V2_G07_ACCEPTANCE_MANIFEST.json"
REQUIRED_CATEGORIES = {
    "clean_install",
    "upgrade",
    "platform_service",
    "offline_partial_failure",
    "secrets",
    "backup_restore",
}


def test_g07_manifest_is_fail_closed_until_exact_candidate_evidence_exists() -> None:
    record = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert record["gate"] == "G07"
    assert record["status"] == "OPEN"
    assert record["acceptance_requires_exact_candidate"] is True
    assert set(record["candidate"]) == {"commit_sha", "version", "ci_run", "artifact_sha256"}
    assert all(value is None for value in record["candidate"].values())
    categories = {entry["id"] for entry in record["evidence_categories"] if entry["required"]}
    assert categories == REQUIRED_CATEGORIES
    assert record["limitations"]

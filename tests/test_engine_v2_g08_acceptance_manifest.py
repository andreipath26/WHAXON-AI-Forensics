"""Fail-closed G08 exact-candidate CI acceptance manifest checks."""
from __future__ import annotations

import json
from pathlib import Path


MANIFEST = Path(__file__).resolve().parents[1] / "docs" / "ENGINE_V2_G08_ACCEPTANCE_MANIFEST.json"
REQUIRED_CATEGORIES = {"python_matrix", "packaging", "browser", "platform_service", "release_identity"}


def test_g08_manifest_is_fail_closed_until_exact_candidate_evidence_exists() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["gate"] == "G08"
    assert data["status"] == "OPEN"
    assert data["acceptance_requires_exact_candidate"] is True
    assert {item["id"] for item in data["evidence_categories"]} == REQUIRED_CATEGORIES
    candidate = data["candidate"]
    assert candidate["commit_sha"] is None
    assert candidate["ci_run"] is None
    assert candidate["workflow_run"] is None
    assert candidate["artifact_digests"] == []
    for item in data["evidence_categories"]:
        assert item["required"] is True
        assert item["checks"]

"""G06 acceptance contract integrity checks.

These checks validate that the candidate-bound manifest covers every canonical UI
route and keeps manual acceptance separate from automated smoke evidence.
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.test_web_ui_v2_route_matrix import UI_V2_ROUTES

MANIFEST = Path(__file__).parents[1] / "docs" / "ENGINE_V2_G06_ACCEPTANCE_MANIFEST.json"


def test_g06_manifest_covers_all_routes_and_is_candidate_bound() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["gate"] == "G06"
    assert data["status"] == "OPEN"
    assert data["acceptance_requires_exact_candidate"] is True
    assert {row["route"] for row in data["routes"]} == set(UI_V2_ROUTES)
    assert all(row["result"] is None for row in data["routes"])
    assert data["candidate"]["commit_sha"] is None
    assert data["acceptance"]["decision"] is None


def test_g06_manifest_preserves_manual_review_boundaries() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    required = set(data["required_evidence"])
    assert "manual visual parity review" in required
    assert "manual accessibility and keyboard/focus review" in required
    assert "security review" in required
    assert all(row["keyboard_and_focus"] == "manual_required" for row in data["routes"])
    assert all(row["responsive_visual_parity"] == "manual_required" for row in data["routes"])
    assert all(row["security_review"] == "manual_required" for row in data["routes"])

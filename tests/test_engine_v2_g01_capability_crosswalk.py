"""Keep the G01 capability/dispatch crosswalk source-backed and explicit."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "ENGINE_V2_G01_CAPABILITY_DISPATCH_CROSSWALK_20261221.md"


def test_g01_crosswalk_is_present_and_does_not_claim_acceptance():
    text = DOC.read_text(encoding="utf-8")
    assert "not** gate" in text
    assert "does not close G01" in text
    assert "Migration status" in text
    assert "Legacy Metasploit/session paths" in text


def test_g01_crosswalk_references_existing_source_and_guard_files():
    assert DOC.read_text(encoding="utf-8")
    paths = (
        "src/whaxon/interfaces/cli/workflow_cmd.py",
        "src/whaxon/interfaces/web/server.py",
        "src/whaxon/interfaces/tui/screens/workflows.py",
        "src/whaxon/interfaces/gui/app.py",
        "tests/test_engine_v2_legacy_callsite_inventory.py",
        "tests/test_workflow_run_requests.py",
    )
    for relative in paths:
        assert (ROOT / relative).is_file(), relative


def test_g01_crosswalk_preserves_separate_readiness_states():
    text = DOC.read_text(encoding="utf-8")
    for state in ("registered", "ready", "plan-authorable", "approved", "dispatched", "result-sealed"):
        assert state in text
    assert "provider qualification" in text

"""Static contract guard for the canonical UI-03 Run & Orchestration page."""

from pathlib import Path

TEMPLATE = Path(__file__).parents[1] / "src/whaxon/interfaces/web/templates/ui_v2_run.html"


def test_run_page_exposes_only_reviewable_v2_lifecycle_controls():
    html = TEMPLATE.read_text(encoding="utf-8")
    required_ids = {
        "v2-create-plan", "v2-load-plan", "v2-submit-run", "v2-cancel-run",
        "v2-inspect-report", "v2-propose-followups", "v2-save-followups",
        "v2-recovery-panel", "v2-run-message", "v2-provider-inventory",
    }
    for control_id in required_ids:
        assert f'id="{control_id}"' in html, control_id
    assert "/api/v2/workflow-proposals" in html
    assert "/api/v2/workflows/" in html
    assert "/api/v2/scope/check" in html
    assert "/api/v2/workflows/" in html and "/run" in html
    assert "approval" in html.lower()
    assert "recovery" in html.lower()


def test_run_page_has_no_live_legacy_execution_submission():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'fetch("/api/run"' not in html
    assert 'fetch("/api/ai/run"' not in html
    assert "Legacy direct-run cancellation is unavailable" in html
    assert "Creates a saved Engine V2 plan" in html

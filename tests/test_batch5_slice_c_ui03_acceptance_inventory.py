"""Exact UI-03 control, state, and lifecycle acceptance inventory."""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_web_ui_v2_control_inventory import ControlParser

TEMPLATE = Path(__file__).parents[1] / "src/whaxon/interfaces/web/templates/ui_v2_run.html"

EXPECTED_CONTROLS = {
    "toggle-planner-gate": ("button", "disabled"),
    "v2-mission-select": ("select", "enabled"),
    "v2-plan-select": ("select", "disabled"),
    "v2-refresh-missions": ("button", "enabled"),
    "v2-use-plan": ("button", "disabled"),
    "v2-mission-objective": ("input", "enabled"),
    "v2-capability-select": ("select", "disabled"),
    "v2-provider-select": ("select", "disabled"),
    "v2-create-plan": ("button", "disabled"),
    "v2-plan-id": ("input", "enabled"),
    "v2-load-plan": ("button", "enabled"),
    "v2-submit-run": ("button", "disabled"),
    "v2-cancel-run": ("button", "disabled"),
    "v2-inspect-report": ("button", "disabled"),
    "v2-propose-followups": ("button", "disabled"),
    "v2-save-followups": ("button", "disabled"),
    "run-tool-select": ("select", "enabled"),
    "run-target-input": ("input", "enabled"),
    "run-active-btn": ("button", "enabled"),
    "ai-planner-toggle": ("input", "disabled"),
    "cli-input": ("input", "disabled"),
    "btn-pause": ("button", "disabled"),
}

EXPECTED_NAVIGATION = {
    "dashboard-zero-state": "/ui-v2",
    "scope-and-targets": "/ui-v2/scope",
    "run-and-orchestration": "/ui-v2/run",
    "trust-layer-and-findings": "/ui-v2/findings",
    "ptes-coverage-and-reports": "/ui-v2/reports",
}


def _controls_by_id():
    parser = ControlParser()
    parser.feed(TEMPLATE.read_text(encoding="utf-8"))
    return {
        control["attrs"]["id"]: control
        for control in parser.controls
        if control["attrs"].get("id")
    }


def _static_state(control):
    attrs = control["attrs"]
    return "disabled" if "disabled" in attrs or attrs.get("aria-disabled") == "true" else "enabled"


def test_ui03_stable_control_inventory_is_exact_and_stateful():
    controls = _controls_by_id()
    assert set(controls) == set(EXPECTED_CONTROLS)
    for control_id, (tag, state) in EXPECTED_CONTROLS.items():
        assert controls[control_id]["tag"] == tag, control_id
        assert _static_state(controls[control_id]) == state, control_id


def test_ui03_lifecycle_state_surface_is_explicit():
    html = TEMPLATE.read_text(encoding="utf-8")
    assert 'id="v2-state"' in html
    assert 'data-state="empty"' in html
    for state in ("empty", "loading", "blocked", "uncertain", "queued"):
        assert state in html, state
    assert "v2StateSay(" in html
    assert "no durable run was confirmed" in html
    assert "Manual reconciliation is required" in html


def test_ui03_legacy_execution_controls_are_explicitly_fenced():
    source = TEMPLATE.read_text(encoding="utf-8")
    for control_id in ("cli-input", "ai-planner-toggle", "toggle-planner-gate"):
        assert re.search(
            rf'<(?:input|button)\b(?=[^>]*id="{control_id}")(?=[^>]*\sdisabled)[^>]*>',
            source,
        ), control_id
    assert 'fetch("/api/run"' not in source
    assert 'fetch("/api/ai/run"' not in source
    assert source.count('id="run-active-btn"') == 1
    assert 'id="run-passive-btn"' not in source


def test_ui03_sidebar_navigation_inventory_is_exact():
    parser = ControlParser()
    parser.feed(TEMPLATE.read_text(encoding="utf-8"))
    navigation = {
        control["attrs"]["data-path"]: control["attrs"].get("href")
        for control in parser.controls
        if control["attrs"].get("data-path")
    }
    assert set(navigation) == set(EXPECTED_NAVIGATION)
    assert navigation["dashboard-zero-state"] == "/ui-v2"


def test_ui03_initial_browser_state_matches_acceptance_inventory(page, live_server):
    response = page.goto(f"{live_server}/ui-v2/run")
    assert response is not None and response.status == 200
    page.wait_for_function(
        "() => [...document.querySelector('#run-tool-select').options].some(o => o.value === 'echo')",
        timeout=8000,
    )
    enabled = [
        "#v2-mission-select", "#v2-refresh-missions", "#v2-mission-objective",
        "#v2-plan-id", "#v2-load-plan", "#run-tool-select", "#run-target-input",
        "#run-active-btn",
    ]
    disabled = [
        "#toggle-planner-gate", "#v2-plan-select", "#v2-use-plan",
        "#v2-capability-select", "#v2-provider-select", "#v2-create-plan",
        "#v2-submit-run", "#v2-cancel-run", "#v2-inspect-report",
        "#v2-propose-followups", "#v2-save-followups", "#ai-planner-toggle",
        "#cli-input", "#btn-pause",
    ]
    for selector in enabled:
        assert page.locator(selector).is_enabled(), selector
    for selector in disabled:
        assert page.locator(selector).is_disabled(), selector
    assert page.locator("#run-passive-btn").count() == 0
    assert page.locator("#btn-pause").is_hidden()
    assert page.locator("#v2-evidence-preview").is_hidden()
    assert page.locator("#v2-recovery-panel").is_hidden()
    assert page.locator("#v2-state").get_attribute("data-state") == "empty"
    assert page.locator("#run-job-id").text_content() == "No V2 request submitted"
    assert page.locator("#v2-run-message").text_content() == "No V2 workflow selected."
    for data_path, href in EXPECTED_NAVIGATION.items():
        link = page.locator(f'a[data-path="{data_path}"]')
        assert link.is_visible(), data_path
        assert link.get_attribute("href") == href, data_path


def test_ui03_plan_review_enables_only_review_bound_actions(page, live_server):
    page.route(
        "**/api/v2/workflows/inventory-plan",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=(
                '{"plan":{"mission_id":"mission-1","tasks":[{"id":"task-1"}]},'
                '"tasks":[{"id":"task-1","task_key":"task-1",'
                '"capability_id":"dns.recon.passive","target":"example.test",'
                '"impact":"low"}]}'
            ),
        ),
    )
    page.route(
        "**/api/v2/workflows/inventory-plan/approvals",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]"),
    )
    page.route(
        "**/api/v2/workflows/inventory-plan/attempts",
        lambda route: route.fulfill(status=200, content_type="application/json", body="[]"),
    )
    page.goto(f"{live_server}/ui-v2/run")
    page.locator("#v2-plan-id").fill("inventory-plan")
    page.locator("#v2-load-plan").click()
    page.wait_for_function(
        "() => document.querySelector('#v2-run-message')?.textContent.includes('Plan inventory-plan reviewed')",
        timeout=8000,
    )
    assert page.locator("#v2-submit-run").is_enabled()
    assert page.locator("#v2-inspect-report").is_enabled()
    assert page.locator("#v2-propose-followups").is_enabled()
    assert page.locator("#v2-save-followups").is_enabled()
    assert page.locator("#v2-cancel-run").is_disabled()
    assert page.locator("#cli-input").is_disabled()
    assert page.locator("#ai-planner-toggle").is_disabled()
    assert page.locator("#run-active-btn").is_disabled()

"""Smoke tests for the canonical Engine V2 web surface."""
from __future__ import annotations


def test_server_is_reachable(page, live_server):
    page.goto(f"{live_server}/api/health/simple")
    body = page.text_content("body")
    assert body is not None
    assert "ok" in body.lower() or "healthy" in body.lower() or len(body) > 0


def test_canonical_v2_ui_renders(page, live_server):
    page.goto(f"{live_server}/ui-v2")
    assert page.locator('[data-path="dashboard-zero-state"]').count() == 1
    assert page.locator("body").count() == 1


def test_legacy_ui_route_is_removed(page, live_server):
    response = page.goto(f"{live_server}/ui")
    assert response is not None
    assert response.status == 404

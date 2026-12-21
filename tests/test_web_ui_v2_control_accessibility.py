"""Cross-route G06 browser contract for visible controls.

This is a runtime guard: source inventories alone cannot prove that controls
remain named, keyboard-focusable, and non-placeholder after page JavaScript
has run.
"""
from __future__ import annotations

UI_V2_ROUTES = (
    "/ui-v2", "/ui-v2/dashboard", "/ui-v2/scope", "/ui-v2/run",
    "/ui-v2/findings", "/ui-v2/report", "/ui-v2/reports", "/ui-v2/history",
    "/ui-v2/diagnostics", "/ui-v2/evidence", "/ui-v2/ai", "/ui-v2/retest",
    "/ui-v2/chains", "/ui-v2/adapters", "/ui-v2/settings", "/ui-v2/audit",
    "/ui-v2/monitoring", "/ui-v2/bas", "/ui-v2/bug-bounty",
    "/ui-v2/compliance", "/ui-v2/ptaas", "/ui-v2/threat-intel",
    "/ui-v2/approvals",
)


def test_all_canonical_routes_have_named_keyboard_safe_visible_controls(page, live_server):
    """Reject visible unnamed buttons or dead '#' navigation on any UI page."""
    for route in UI_V2_ROUTES:
        response = page.goto(f"{live_server}{route}")
        assert response is not None and response.status == 200, route
        page.wait_for_timeout(100)
        bad_buttons = page.locator("main button:visible").evaluate_all(
            """nodes => nodes
              .filter(node => !node.disabled)
              .filter(node => {
                const name = (node.getAttribute('aria-label')
                  || node.getAttribute('title')
                  || node.innerText || '').trim();
                return !name || node.tabIndex < 0;
              })
              .map(node => ({
                id: node.id,
                text: node.innerText.trim(),
                aria: node.getAttribute('aria-label'),
                tabIndex: node.tabIndex,
              }))"""
        )
        assert not bad_buttons, f"{route}: visible controls are unnamed or not keyboard-focusable: {bad_buttons}"
        dead_links = page.locator("main a:visible").evaluate_all(
            """nodes => nodes
              .filter(node => node.getAttribute('href') === '#')
              .map(node => ({text: node.innerText.trim(), id: node.id}))"""
        )
        assert not dead_links, f"{route}: visible dead links remain: {dead_links}"

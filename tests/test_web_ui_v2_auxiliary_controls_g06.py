"""G06 qualification of auxiliary workspace control boundaries."""


def test_auxiliary_workspaces_keep_reference_controls_non_executable(page, live_server):
    """Only the live WHAXON panel may expose enabled main-page buttons."""
    for route, panel_id in (
        ("/ui-v2/bug-bounty", "#whaxon-live-bug-bounty"),
        ("/ui-v2/compliance", "#whaxon-live-compliance"),
        ("/ui-v2/ptaas", "#whaxon-live-ptaas"),
    ):
        page.goto(f"{live_server}{route}")
        panel = page.locator(panel_id)
        assert panel.is_visible()
        page.wait_for_function(
            "(selector) => document.querySelector(selector)?.querySelector('[role=status]')"
            " || document.querySelector(selector)?.textContent",
            arg=panel_id,
            timeout=10000,
        )
        enabled = page.locator("main button:visible").evaluate_all(
            """(buttons, selector) => buttons
              .filter(button => !button.closest(selector))
              .filter(button => !button.disabled)
              .map(button => (button.innerText || button.textContent || '').trim())
              .filter(Boolean)""",
            panel_id,
        )
        assert enabled == [], f"{route} has enabled reference controls: {enabled}"

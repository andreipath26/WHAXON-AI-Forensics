from __future__ import annotations

import json

from playwright.sync_api import Page, expect

_SAMPLE_PROGRAM = """Public programs
Acme Bug Bounty
Max reward
€2,000
Critical
€100
€500
€1000
€2000
https://api.acme.example
API
Critical
Please append to your user-agent header the following value: ' acme-bh-01 '.
"""


def _har_doc(url: str, body: str) -> dict:
    return {
        "log": {
            "entries": [
                {
                    "request": {"method": "GET", "url": url, "headers": []},
                    "response": {
                        "status": 200,
                        "headers": [],
                        "content": {"text": body},
                    },
                }
            ]
        }
    }


def test_web_bounty_full_ui_workflow(page: Page, live_server: str) -> None:
    har_a = json.dumps(_har_doc("https://api.acme.example/items/42", '{"item":42}'))
    har_b = json.dumps(_har_doc("https://api.acme.example/items/42", '{"item":42}'))

    page.goto(f"{live_server}/ui-v2/bug-bounty")
    page.wait_for_selector("#bounty-import-text", timeout=8000)
    page.locator("#bounty-import-text").fill(_SAMPLE_PROGRAM)
    page.locator("#bounty-import-submit").click()
    page.wait_for_function(
        "() => !document.querySelector('#bounty-policy-save')?.disabled",
        timeout=8000,
    )
    page.locator("#bounty-policy-save").click()
    page.wait_for_function(
        "() => document.querySelector('#bounty-import-status')?.textContent.includes('Saved policy')",
        timeout=8000,
    )
    expect(page.locator("#bounty-policies-list")).to_contain_text("acme-bug-bounty")

    page.locator("#bounty-diff-slug").fill("acme-bug-bounty")
    page.locator("#bounty-diff-har-a").fill(har_a)
    page.locator("#bounty-diff-har-b").fill(har_b)
    page.locator("#bounty-diff-run").click()
    page.wait_for_function(
        "() => !document.querySelector('#bounty-report-run')?.disabled",
        timeout=8000,
    )
    page.locator("#bounty-report-run").click()
    page.wait_for_function(
        "() => document.querySelector('#bounty-analysis-status')?.textContent.includes('Generated yeswehack report')",
        timeout=8000,
    )
    assert "Acme Bug Bounty" in page.locator("#bounty-analysis-output").inner_text()

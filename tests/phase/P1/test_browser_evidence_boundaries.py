"""P1 regression coverage for browser evidence redaction and bounds."""
from __future__ import annotations

import pytest

from whaxon.core.browser_evidence import package_browser_evidence


def test_browser_evidence_redacts_url_query_and_standard_jwt():
    package = package_browser_evidence(
        session_id="browser-session-1",
        url="https://app.example.test/view?token=query-secret&user=alice",
        dom_html=(
            "<div>eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.signature-value</div>"
        ),
        console_errors=("accessToken=console-secret",),
        screenshot_bytes=b"png",
    )

    assert "query-secret" not in package.url
    assert "alice" not in package.url
    assert "eyJhbGciOiJIUzI1NiJ9" not in package.redacted_dom_excerpt
    assert "console-secret" not in package.console_errors[0]


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"session_id": "bad id"}, "session_id"),
        ({"session_id": "s1", "max_dom_chars": 0}, "DOM limit"),
        ({"session_id": "s1", "max_dom_chars": 1_000_001}, "DOM limit"),
    ],
)
def test_browser_evidence_rejects_malformed_or_unbounded_inputs(kwargs, error):
    base = {
        "session_id": "s1",
        "url": "https://app.example.test/",
        "dom_html": "<html />",
        "screenshot_bytes": b"png",
    }
    base.update(kwargs)

    with pytest.raises((ValueError, TypeError), match=error):
        package_browser_evidence(**base)


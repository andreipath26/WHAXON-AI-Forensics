"""Tests for isolated assessment browser workspace (A160-A169)."""
from __future__ import annotations

import pytest

from whaxon.core.browser_workspace import (
    BrowserWorkspaceError,
    BrowserWorkspaceManager,
)


def test_browser_workspace_isolation_redaction_and_ai_context(tmp_path) -> None:
    mgr = BrowserWorkspaceManager(tmp_path / "browser")
    sess = mgr.create_session(
        assessment_id="assess-1",
        allowed_origins=("https://app.example.com",),
    )

    nav = mgr.record_navigation(
        sess.session_id,
        url="https://app.example.com/login",
        status_code=200,
        headers={"Cookie": "session=secret", "Content-Type": "text/html"},
    )
    assert nav["headers"]["Cookie"] == "[REDACTED]"
    assert nav["headers"]["Content-Type"] == "text/html"

    with pytest.raises(BrowserWorkspaceError, match="outside allowed origins"):
        mgr.record_navigation(sess.session_id, url="https://evil.example.net/", status_code=200)

    mgr.record_screenshot(sess.session_id, name="login_01.png", sha256="a" * 64)
    ctx = mgr.shared_ai_context(sess.session_id)
    assert ctx["grants_authority"] is False
    assert ctx["screenshot_count"] == 1
    assert ctx["recent_urls"] == ["https://app.example.com/login"]

    mgr.close_session(sess.session_id)
    with pytest.raises(BrowserWorkspaceError, match="is closed"):
        mgr.record_screenshot(sess.session_id, name="after.png", sha256="b" * 64)

"""Tests for Batch 9 items 6-10: chat bridge, browser extension/evidence, retention, goals."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time

import pytest

from whaxon.core.browser_evidence import package_browser_evidence
from whaxon.core.browser_extension import (
    BrowserExtensionError,
    handoff_extension_navigation,
    validate_extension_manifest,
)
from whaxon.core.browser_workspace import BrowserWorkspaceManager
from whaxon.core.diagnostic_retention import DiagnosticRetentionPolicy
from whaxon.core.goal_ledger import GoalLedger, GoalLedgerError
from whaxon.core.operator_chat_bridge import ChatBridgeError, parse_operator_bridge_command


def test_operator_chat_bridge_verifies_hmac() -> None:
    secret = b"bridge-secret"
    sig = hmac.new(secret, b"alice:slack:/approve_plan plan-1", hashlib.sha256).hexdigest()
    cmd = parse_operator_bridge_command(
        operator_id="alice",
        channel="slack",
        raw_text="/approve_plan plan-1",
        signature_hex=sig,
        shared_secret=secret,
    )
    assert cmd.explicit_approval is True
    assert cmd.target_id == "plan-1"

    with pytest.raises(ChatBridgeError, match="signature"):
        parse_operator_bridge_command(
            operator_id="alice",
            channel="slack",
            raw_text="/cancel job-1",
            signature_hex="0" * 64,
            shared_secret=secret,
        )


def test_browser_extension_evidence_retention_and_goals(tmp_path) -> None:
    with pytest.raises(BrowserExtensionError, match="<all_urls>"):
        validate_extension_manifest(json.dumps({"extension_id": "e1", "version": "1.0", "permissions": ["<all_urls>"]}))

    mgr = BrowserWorkspaceManager(tmp_path / "bw")
    sess = mgr.create_session(assessment_id="a1", allowed_origins=("https://app.example.com",))
    ext_secret = b"ext-secret"
    sig = hmac.new(ext_secret, f"{sess.session_id}:https://app.example.com/p:200".encode(), hashlib.sha256).hexdigest()
    nav = handoff_extension_navigation(
        mgr,
        session_id=sess.session_id,
        url="https://app.example.com/p",
        status_code=200,
        signature_hex=sig,
        extension_secret=ext_secret,
    )
    assert nav["status_code"] == 200

    pkg = package_browser_evidence(
        session_id=sess.session_id,
        url="https://app.example.com/p",
        dom_html="<input value='token=abc123'>",
        console_errors=("Bearer supersecret",),
        screenshot_bytes=b"png",
    )
    assert "abc123" not in pkg.redacted_dom_excerpt
    assert "supersecret" not in pkg.console_errors[0]

    diag = tmp_path / "diag"
    diag.mkdir()
    old = diag / "old.log"
    old.write_bytes(b"old")
    os.utime(old, (time.time() - 30 * 86400, time.time() - 30 * 86400))
    removed = DiagnosticRetentionPolicy(max_age_days=7).prune(diag)
    assert removed == ["old.log"]

    goals = GoalLedger()
    goals.create(goal_id="g1", objective="Check auth", owner="alice")
    with pytest.raises(GoalLedgerError, match="evidence_ref"):
        goals.update_status("g1", status="achieved")
    updated = goals.update_status("g1", status="achieved", evidence_ref="ev-1")
    assert updated.revision == 2

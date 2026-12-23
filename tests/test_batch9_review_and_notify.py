"""Tests for Batch 9 items 1-5: code review assist, patch diff, email, telegram, enterprise."""
from __future__ import annotations

import pytest

from whaxon.core.code_review_assist import scan_source_for_review_hits
from whaxon.core.notify_email import EmailNotificationError, EmailPolicy, build_email_message
from whaxon.core.notify_enterprise import build_slack_payload, build_teams_payload
from whaxon.core.notify_telegram import build_telegram_payload
from whaxon.core.patch_diff import compare_patch_versions


def test_code_review_assist_and_patch_diff(tmp_path) -> None:
    src = tmp_path / "app.py"
    src.write_text("import os\nos.system(cmd)\n", encoding="utf-8")
    hits = scan_source_for_review_hits(tmp_path, "app.py")
    assert len(hits) == 1
    assert hits[0].pattern_id == "shell_exec"

    diff = compare_patch_versions("os.system(cmd)\n", "subprocess.run(['id'])\n")
    assert diff.added_lines == 1
    assert diff.removed_lines == 1
    assert diff.requires_retest is True


def test_notification_adapters_email_telegram_enterprise() -> None:
    policy = EmailPolicy(sender="noreply@whaxon.local", allowed_domains=("example.com",))
    msg = build_email_message(
        policy=policy,
        recipient="sec@example.com",
        subject="Verified Finding",
        body="Details",
    )
    assert msg["To"] == "sec@example.com"
    with pytest.raises(EmailNotificationError, match="header injection"):
        build_email_message(policy=policy, recipient="sec@example.com", subject="Bad\r\n", body="x")

    tg = build_telegram_payload(chat_id="-10012345", title="Alert!", body="SQLi.")
    assert tg["parse_mode"] == "MarkdownV2"
    assert "\\!" in str(tg["text"])

    s_url, s_body = build_slack_payload(
        webhook_url="https://hooks.slack.com/services/T/B/X",
        title="SQLi",
        summary="Found",
        severity="high",
    )
    assert s_url.startswith("https://")
    assert "blocks" in s_body

    _t_url, t_body = build_teams_payload(
        webhook_url="https://outlook.office.com/webhook/123",
        title="SQLi",
        summary="Found",
        severity="high",
    )
    assert t_body["type"] == "message"

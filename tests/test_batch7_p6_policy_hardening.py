"""Batch 7 P6: versioned programme review, change suspension, and audit gates."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from whaxon.core import bounty_ingest
from whaxon.core.program_policy import (
    PolicyError,
    load_policy,
    policy_status,
    resolve_for_host,
    review_policy,
    save_policy,
    set_policy_activation,
    suspend_policy_if_stale,
)

_PAGE = """Public programs
P6 Example
https://app.example.org
Web application
High
"""


def _seed(data_dir):
    draft = bounty_ingest.ingest_yeswehack_text(_PAGE, "https://yeswehack.com/programs/p6-example")
    save_policy(data_dir, draft["policy_draft"])
    return draft


def test_review_approves_exact_version_and_resolves_only_after_audit(tmp_path):
    draft = _seed(tmp_path)
    policy = load_policy(tmp_path, "p6-example")
    assert policy.data["source"]["content_sha256"] == draft["source"]["content_sha256"]
    set_policy_activation(tmp_path, "p6-example", active=True)
    assert policy_status(load_policy(tmp_path, "p6-example"))["state"] == "review_required"

    approved = review_policy(
        tmp_path, "p6-example", reviewer="operator", expected_version=1,
        source_sha256=draft["source"]["content_sha256"],
        now=datetime(2026, 12, 22, tzinfo=UTC),
    )
    status = policy_status(approved, now=datetime(2026, 12, 23, tzinfo=UTC))
    assert status["effective"] is True
    assert status["state"] == "approved"
    assert resolve_for_host(tmp_path, "app.example.org").slug == "p6-example"


def test_policy_content_change_suspends_and_versions_the_approval(tmp_path):
    _seed(tmp_path)
    review_policy(tmp_path, "p6-example", reviewer="operator", now=datetime(2026, 12, 22, tzinfo=UTC))
    changed = load_policy(tmp_path, "p6-example").data
    changed["scope"]["in_scope"][0]["scope"] = "https://changed.example.org"
    save_policy(tmp_path, changed)
    current = load_policy(tmp_path, "p6-example")
    assert current.data["policy_version"] == 2
    assert policy_status(current)["state"] == "review_required"
    with pytest.raises(PolicyError, match="not operational"):
        resolve_for_host(tmp_path, "changed.example.org")


def test_stale_review_is_fail_closed_and_persisted_as_suspension(tmp_path):
    _seed(tmp_path)
    review_policy(tmp_path, "p6-example", reviewer="operator", now=datetime(2026, 1, 1, tzinfo=UTC))
    current = load_policy(tmp_path, "p6-example")
    assert policy_status(current, now=datetime(2026, 2, 2, tzinfo=UTC))["state"] == "suspended_stale"
    suspended = suspend_policy_if_stale(tmp_path, "p6-example", now=datetime(2026, 2, 2, tzinfo=UTC))
    assert suspended.data["ai_policy"]["activation"] == "suspended_requires_review"
    assert policy_status(suspended)["effective"] is False


def test_missing_audit_coverage_and_source_digest_never_become_effective(tmp_path):
    _seed(tmp_path)
    policy = load_policy(tmp_path, "p6-example")
    data = policy.data
    data["ai_policy"]["activation"] = "active"
    data["review"] = {
        "status": "approved",
        "reviewed_at": datetime.now(UTC).isoformat(),
        "reviewed_policy_fingerprint": "wrong",
    }
    data["audit"] = {"complete": True, "coverage": ["scope", "activation"]}
    save_policy(tmp_path, data)
    assert policy_status(load_policy(tmp_path, "p6-example"))["effective"] is False


def test_review_rejects_source_digest_mismatch(tmp_path):
    _seed(tmp_path)
    with pytest.raises(PolicyError, match="source digest"):
        review_policy(tmp_path, "p6-example", reviewer="operator", source_sha256="bad")

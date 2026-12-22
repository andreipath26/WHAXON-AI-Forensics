"""Batch 7 P6: bounded supervised bounty campaign lifecycle."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from whaxon.core.bounty.campaign import (
    CampaignError,
    approve_campaign,
    audit_campaign,
    create_campaign,
    get_campaign,
    pause_campaign,
    propose_request,
    release_request,
    start_campaign,
    stop_campaign,
)
from whaxon.core.program_policy import save_policy, set_policy_activation


def _seed(data_dir: Path) -> None:
    save_policy(data_dir, {
        "slug": "p6-program",
        "platform": "other",
        "program_url": "https://program.example/p6",
        "title": "P6 controlled lab",
        "tools": {"mode": "allowlist", "allowlist": ["har-review"], "denylist": []},
        "scope": {"in_scope": ["target.example"], "out_of_scope": []},
        "reward_model": {"type": "grid", "currency": "EUR", "grid": []},
        "ai_policy": {"activation": "inactive", "execution_enabled": False},
    })
    set_policy_activation(data_dir, "p6-program", active=True)


def _create(data_dir: Path, **kwargs):
    return create_campaign(
        data_dir,
        program_slug="p6-program",
        target="https://target.example/authorized",
        permissions=["observe.har"],
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        max_requests=2,
        max_concurrency=1,
        max_requests_per_second=2,
        max_cost_microusd=10,
        campaign_id="campaign-p6",
        **kwargs,
    )


def test_campaign_requires_active_policy_and_exact_scope(tmp_path: Path):
    _seed(tmp_path)
    set_policy_activation(tmp_path, "p6-program", active=False)
    with pytest.raises(CampaignError, match="explicitly active"):
        _create(tmp_path)
    set_policy_activation(tmp_path, "p6-program", active=True)
    with pytest.raises(CampaignError, match="outside program policy"):
        create_campaign(tmp_path, program_slug="p6-program", target="https://other.example", permissions=["x"], expires_at=datetime.now(UTC) + timedelta(hours=1))


def test_campaign_lifecycle_is_bounded_and_audited(tmp_path: Path):
    _seed(tmp_path)
    created = _create(tmp_path)
    assert created["status"] == "draft"
    assert created["envelope"]["execution_enabled"] is False
    approve_campaign(tmp_path, "campaign-p6", actor="alice")
    start_campaign(tmp_path, "campaign-p6", actor="alice")
    proposed = propose_request(tmp_path, "campaign-p6", request_id="request-1", permission="observe.har", human_confirmed=True, actor="alice")
    assert proposed["execution_submitted"] is False
    assert proposed["external_action"] is False
    with pytest.raises(CampaignError, match="concurrency"):
        propose_request(tmp_path, "campaign-p6", request_id="request-2", permission="observe.har", human_confirmed=True)
    release_request(tmp_path, "campaign-p6", request_id="request-1")
    pause_campaign(tmp_path, "campaign-p6", reason="operator review")
    assert get_campaign(tmp_path, "campaign-p6")["status"] == "paused"
    audit = audit_campaign(tmp_path, "campaign-p6")
    assert audit["integrity"] == "valid"
    assert [event["event"] for event in audit["events"]] == [
        "campaign.created", "campaign.approved", "campaign.started", "request.proposed",
        "request.released", "campaign.paused",
    ]
    assert all(event["digest"] for event in audit["events"])


def test_emergency_stop_is_latched_and_blocks_resume(tmp_path: Path):
    _seed(tmp_path)
    _create(tmp_path)
    approve_campaign(tmp_path, "campaign-p6")
    start_campaign(tmp_path, "campaign-p6")
    stopped = stop_campaign(tmp_path, "campaign-p6", reason="operator emergency")
    assert stopped["status"] == "stopped"
    assert stopped["emergency_stop"] is True
    with pytest.raises(CampaignError, match="stopped"):
        start_campaign(tmp_path, "campaign-p6")


def test_limits_permissions_confirmation_and_audit_tamper_detection(tmp_path: Path):
    _seed(tmp_path)
    _create(tmp_path)
    approve_campaign(tmp_path, "campaign-p6")
    start_campaign(tmp_path, "campaign-p6")
    with pytest.raises(CampaignError, match="human_confirmed"):
        propose_request(tmp_path, "campaign-p6", request_id="request-1", permission="observe.har")
    with pytest.raises(CampaignError, match="outside"):
        propose_request(tmp_path, "campaign-p6", request_id="request-1", permission="network.execute", human_confirmed=True)
    audit_path = tmp_path / "campaigns" / "campaign-p6.audit.jsonl"
    lines = audit_path.read_text(encoding="utf-8").splitlines()
    audit_path.write_text(lines[0] + "\n" + json.dumps({"tampered": True}) + "\n", encoding="utf-8")
    with pytest.raises(CampaignError, match="audit chain"):
        audit_campaign(tmp_path, "campaign-p6")


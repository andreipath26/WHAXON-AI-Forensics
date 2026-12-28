"""Engine V2 passive-recon lifecycle and legacy-dispatch retirement tests."""
from __future__ import annotations

import pytest

from whaxon.core.recon import ReconRunner
from whaxon.core.workflow import WorkflowPlan, WorkflowTask
from whaxon.interfaces.legacy_execution import LegacyExecutionRetired


def _v2_recon_proposal(mission_id="mission-1"):
    task = WorkflowTask(
        id="task-dns", capability_id="dns.recon.passive", target="127.0.0.1",
        inputs={}, permissions=("network.dns_query",), impact="moderate",
        timeout_s=30, idempotency_key="recon-test-key",
    )
    plan = WorkflowPlan(
        mission_id=mission_id, tasks=(task,), metadata={
            "proposal_type": "passive_recon",
            "provider_bindings": {"task-dns": {
                "provider_id": "provider.dns", "provider_version": "1",
                "manifest_fingerprint": "a" * 64,
            }},
        },
    )
    return {"status": "proposed", "plan": plan.to_dict(), "digest": plan.digest}


def test_v2_proposal_persists_without_running_registered_legacy_check(monkeypatch):
    runner = ReconRunner(
        scope=type("Scope", (), {
            "check": lambda self, target: type("Match", (), {"allowed": True})(),
        })(), bus=object(), resolver=lambda findings: findings,
    )
    proposal = _v2_recon_proposal()
    saved = []

    class Store:
        def get_mission(self, mission_id):
            return None

    class Core:
        scope = runner._scope
        store = Store()

        def create_mission(self, mission_id, objective):
            pass

        def save_workflow_plan(self, plan_id, plan):
            saved.append((plan_id, plan))
            return True

    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_passive_recon_plan",
        lambda core, **kwargs: proposal,
    )
    result = runner.propose_v2(Core(), "127.0.0.1", mission_id="mission-1", plan_id="plan-1")
    assert result["status"] == "proposed"
    assert result["execution_submitted"] is False
    assert [item[0] for item in saved] == ["plan-1"]


def test_v2_proposal_blocks_out_of_scope_before_workflow_service(monkeypatch):
    scope = type("Scope", (), {
        "check": lambda self, target: type(
            "Match", (), {"allowed": False, "reason": "not authorized"}
        )(),
    })()
    runner = ReconRunner(scope, object(), lambda findings: findings)
    called = []
    monkeypatch.setattr(
        "whaxon.core.workflow_proposals.propose_passive_recon_plan",
        lambda *args, **kwargs: called.append(True),
    )
    result = runner.propose_v2(type("Core", (), {"scope": scope})(), "203.0.113.5")
    assert result["status"] == "blocked"
    assert "outside current scope" in result["reason"]
    assert called == []


def test_v2_queue_delegates_only_persisted_passive_recon_plan():
    request = {"id": "request-1", "status": "queued", "plan_id": "plan-1"}
    calls = []

    class Core:
        def workflow_plan_details(self, plan_id):
            return {"plan": {"metadata": {"proposal_type": "passive_recon"}}}

        def enqueue_workflow_run(self, plan_id, *, principal_id=None):
            calls.append((plan_id, principal_id))
            return request

    result = ReconRunner(object(), object(), lambda findings: findings).queue_v2(
        Core(), "plan-1", principal_id="operator-1"
    )
    assert result["status"] == "queued"
    assert result["request_id"] == "request-1"
    assert calls == [("plan-1", "operator-1")]


def test_v2_queue_rejects_non_recon_plan():
    class Core:
        def workflow_plan_details(self, plan_id):
            return {"plan": {"metadata": {"proposal_type": "tool"}}}

    with pytest.raises(ValueError, match="not a passive recon V2 plan"):
        ReconRunner(object(), object(), lambda findings: findings).queue_v2(Core(), "plan-1")


def test_legacy_recon_run_is_permanently_retired():
    runner = ReconRunner(object(), object(), lambda findings: findings)
    with pytest.raises(LegacyExecutionRetired, match="legacy passive recon dispatch"):
        runner.run("example.test")

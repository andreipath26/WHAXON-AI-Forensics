"""P1 approval decision provenance regressions."""
from __future__ import annotations

import time

import pytest

from whaxon.core.store import JobStore
from whaxon.core.workflow import WorkflowPlan, WorkflowTask


def _store_and_plan(tmp_path):
    store = JobStore(tmp_path / "workflow.db")
    assert store.create_mission("mission-1", "P1 approval provenance test")
    plan = WorkflowPlan(
        mission_id="mission-1",
        tasks=(WorkflowTask(
            id="scan", capability_id="network.port_scan", target="192.0.2.10",
            permissions=("network.scan",), impact="moderate",
        ),),
    )
    assert store.save_workflow_plan("plan-1", plan)
    return store


def test_approval_rationale_is_durable_and_listed(tmp_path):
    store = _store_and_plan(tmp_path)
    assert store.grant_workflow_approval(
        "plan-1", "scan", "approval-1", "operator-1",
        expires_at=time.time() + 300,
        rationale="Approved scoped validation for the registered target.",
    )
    listed = store.list_workflow_approvals("plan-1")
    assert listed[0]["actor"] == "operator-1"
    assert listed[0]["rationale"] == "Approved scoped validation for the registered target."
    assert store.has_valid_workflow_approval("plan-1", "scan")


def test_approval_rationale_is_bound_to_idempotent_consent(tmp_path):
    store = _store_and_plan(tmp_path)
    expiry = time.time() + 300
    assert store.grant_workflow_approval(
        "plan-1", "scan", "approval-1", "operator-1",
        expires_at=expiry, rationale="first decision",
    )
    with pytest.raises(ValueError, match="immutable"):
        store.grant_workflow_approval(
            "plan-1", "scan", "approval-1", "operator-1",
            expires_at=expiry, rationale="changed decision",
        )


def test_approval_rationale_rejects_control_characters_and_oversize(tmp_path):
    store = _store_and_plan(tmp_path)
    with pytest.raises(ValueError, match="rationale"):
        store.grant_workflow_approval(
            "plan-1", "scan", "approval-1", "operator-1",
            expires_at=time.time() + 300, rationale="bad\nreason",
        )
    with pytest.raises(ValueError, match="rationale"):
        store.grant_workflow_approval(
            "plan-1", "scan", "approval-2", "operator-1",
            expires_at=time.time() + 300, rationale="x" * 2001,
        )

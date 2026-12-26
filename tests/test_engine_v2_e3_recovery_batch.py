"""Bounded E3 lifecycle regressions for recovery idempotence and worker fencing."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from whaxon.core import Core
from whaxon.core.outbox import WorkflowEventOutbox
from whaxon.core.workflow import WorkflowPlan, WorkflowTask


def _provider_attempt(tmp_path, *, finished: bool):
    core = Core(tmp_path)
    core.create_mission("mission", "bounded provider recovery fixture")
    manifest = core.providers.manifest_for("tool.nmap")
    core.save_workflow_plan(
        "plan",
        WorkflowPlan(
            "mission",
            (
                WorkflowTask(
                    "scan",
                    "tool.nmap",
                    "192.0.2.10",
                    permissions=manifest.permissions,
                    impact=manifest.impact,
                ),
            ),
            metadata={"provider_bindings": {"scan": {
                "provider_id": manifest.provider_id,
                "provider_version": manifest.provider_version,
                "manifest_fingerprint": manifest.fingerprint,
            }}},
        ),
    )
    claim = core.store.claim_ready_workflow_task("plan", "worker")
    assert claim is not None
    attempt_id = claim["attempt_id"]
    assert core.store.mark_workflow_dispatch_started(
        "plan", attempt_id, provider_execution_id=attempt_id,
    )
    core.store.mark_engine_v2_execution_job(attempt_id, manifest)
    core.store.create(attempt_id)
    if finished:
        assert core.store.set_started(attempt_id, "nmap", "192.0.2.10")
        assert core.store.set_finished(attempt_id, 0, 0.1)
    core.store.finish_task_attempt(
        attempt_id, "uncertain", error="worker lost after dispatch",
    )
    return core, attempt_id


def test_provider_effect_reconciliation_is_idempotent_for_live_job(tmp_path):
    core, _attempt_id = _provider_attempt(tmp_path, finished=False)

    first = core.store.reconcile_provider_effects()
    second = core.store.reconcile_provider_effects()

    assert len(first) == 1
    assert first[0]["recovery_state"] == "in_flight"
    assert second == []
    events = core.store.list_provider_effect_reconciliation(include_resolved=True)
    assert len(events) == 1
    assert events[0]["recovery_state"] == "in_flight"


def test_failed_strict_provider_recovery_is_quarantined_once(tmp_path):
    core, attempt_id = _provider_attempt(tmp_path, finished=True)

    first = core.store.reconcile_provider_effects()
    second = core.store.reconcile_provider_effects()

    assert len(first) == 1
    assert first[0]["automatic_recovery"] is False
    assert first[0]["recovery_state"] == "manual_reconciliation"
    assert second == []
    row = core.store.list_provider_effect_reconciliation(
        include_resolved=True,
    )[0]
    assert row["recovery_state"] == "manual_reconciliation"
    assert core.store.get_workflow_attempt_status(attempt_id) == "uncertain"


def test_explicit_outbox_rejection_does_not_checkpoint(tmp_path):
    core = Core(tmp_path)
    core.create_mission("mission", "outbox acknowledgement fixture")
    core.save_workflow_plan(
        "plan",
        WorkflowPlan("mission", (
            WorkflowTask("task", "fixture", "192.0.2.10"),
        )),
    )
    claim = core.store.claim_ready_workflow_task("plan", "worker")
    assert claim is not None
    core.store.finish_task_attempt(claim["attempt_id"], "succeeded")

    with pytest.raises(RuntimeError, match="did not acknowledge"):
        WorkflowEventOutbox(core.store).deliver(
            "plan", "sink", lambda _event: False,
        )
    assert core.store.get_workflow_event_cursor("plan", "sink") == 0


def test_cancellation_audit_failure_rolls_back_stop_barrier(tmp_path):
    core = Core(tmp_path)
    core.create_mission("mission", "cancellation audit fixture")
    core.save_workflow_plan(
        "plan",
        WorkflowPlan("mission", (
            WorkflowTask("task", "fixture", "192.0.2.10"),
        )),
    )
    request = core.enqueue_workflow_run("plan")
    conn = core.store._conn()
    try:
        conn.execute(
            "CREATE TRIGGER deny_cancellation_audit "
            "BEFORE INSERT ON workflow_events "
            "WHEN NEW.event_type='cancellation_requested' "
            "BEGIN SELECT RAISE(ABORT, 'cancellation audit unavailable'); END"
        )
    finally:
        conn.close()

    with pytest.raises(Exception, match="cancellation audit unavailable"):
        core.cancel_workflow_run_request(request["id"])
    assert core.workflow_run_request(request["id"])["status"] == "queued"
    assert core.store.get_workflow_plan("plan")["status"] == "proposed"


def test_cross_worker_task_claim_respects_durable_parallel_limit(tmp_path):
    core = Core(tmp_path)
    core.create_mission("mission", "multi-worker fencing fixture")
    core.save_workflow_plan(
        "plan",
        WorkflowPlan("mission", (
            WorkflowTask("one", "fixture", "192.0.2.10"),
            WorkflowTask("two", "fixture", "192.0.2.11"),
        )),
    )
    core.store.set_workflow_limits(
        "plan", max_total_attempts=4, max_concurrency=1,
    )

    def claim(worker):
        return Core(tmp_path).store.claim_ready_workflow_task("plan", worker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, ("worker-a", "worker-b")))

    assert sum(item is not None for item in claims) == 1
    assert core.store.list_workflow_attempts("plan")[0]["status"] == "running"
    assert core.store.claim_ready_workflow_task("plan", "worker-c") is None

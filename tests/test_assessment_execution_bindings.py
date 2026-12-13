"""Assessment execution job binding gates the first JobStarted event."""
from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest

from whaxon.core import Core
from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.events import JobStarted, assessment_execution_context
from whaxon.core.sensitive_rekey import rotate_sensitive_database_key
from whaxon.core.sensitive_vault import SensitiveEvidenceVault
from whaxon.core.store import JobStore
from whaxon.core.workflow import WorkflowPlan, WorkflowTask


def _assessment_core(tmp_path):
    core = Core(tmp_path)
    core.create_mission("mission", "authorized assessment")
    core.assessment_store.create_organization(Organization("org", "Org"), "owner")
    core.assessment_store.create_assessment(
        Assessment("assessment", "org", "Assessment"), "owner",
        mission_id="mission",
    )
    core.save_workflow_plan("plan", WorkflowPlan(
        "mission", (WorkflowTask("task", "fixture", "192.0.2.10"),),
    ))
    return core


def _claim_context(core, principal_id="owner"):
    core.enqueue_workflow_run("plan", principal_id=principal_id)
    request = core.workflow_requests.claim("assessment-worker")
    return request["assessment_execution_context"]


def test_job_started_binds_atomically_before_regular_event_handlers(tmp_path):
    core = _assessment_core(tmp_path)
    job_id = "v2-assessment-job"
    core.store.mark_engine_v2_execution_job(job_id)
    context = _claim_context(core)

    with assessment_execution_context(context):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))

    conn = core.store._conn()
    try:
        job = conn.execute("SELECT id,tool,target FROM jobs WHERE id=?", (job_id,)).fetchone()
        binding = conn.execute(
            "SELECT assessment_id,binding_kind FROM assessment_execution_bindings "
            "WHERE job_lookup_key=?",
            (core.store.sensitive_lookup_token("assessment_execution_bindings:job_id", job_id),),
        ).fetchone()
        event = conn.execute(
            "SELECT actor_id,payload_json FROM assessment_events "
            "WHERE event_type='assessment_execution_job_bound'",
        ).fetchone()
    finally:
        conn.close()
    assert job is not None
    assert binding["assessment_id"] == "assessment"
    assert binding["binding_kind"] == "assessment_execution"
    assert event["actor_id"] == "owner"
    assert json.loads(event["payload_json"])["run_request_id"] == context["run_request_id"]
    raw = sqlite3.connect(core.store.path)
    stored_binding = raw.execute(
        "SELECT job_id,assessment_id,organization_id,mission_id,run_request_id,bound_by "
        "FROM assessment_execution_bindings"
    ).fetchone()
    stored_context = raw.execute(
        "SELECT execution_context_json FROM workflow_run_requests WHERE id=?",
        (context["run_request_id"],),
    ).fetchone()[0]
    raw.close()
    for identifier in ("v2-assessment-job", "owner", "assessment", "org", "mission"):
        assert identifier not in repr(stored_binding)
        assert identifier not in repr(stored_context)

def test_direct_assessment_plan_run_is_rejected_before_dispatch(tmp_path):
    core = _assessment_core(tmp_path)
    dispatched = []

    async def dispatch(*args, **kwargs):
        dispatched.append((args, kwargs))

    with pytest.raises(PermissionError, match="authorized durable queue"):
        asyncio.run(core.run_workflow_plan(
            "plan", authorize=lambda _task: True, dispatch=dispatch,
        ))

    assert dispatched == []
    conn = core.store._conn()
    try:
        assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM task_attempts").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM assessment_execution_bindings").fetchone()[0] == 0
    finally:
        conn.close()


def test_forged_cross_organization_execution_context_is_rejected(tmp_path):
    core = _assessment_core(tmp_path)
    job_id = "v2-cross-organization"
    core.store.mark_engine_v2_execution_job(job_id)
    context = dict(_claim_context(core))
    context["organization_id"] = "attacker-org"

    with assessment_execution_context(context), pytest.raises(PermissionError):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))
    assert core.store.get(job_id) is None

def test_invalid_assessment_context_blocks_job_started_persistence(tmp_path):
    core = _assessment_core(tmp_path)
    job_id = "v2-denied-job"
    core.store.mark_engine_v2_execution_job(job_id)
    context = _claim_context(core)
    conn = core.store._conn()
    conn.execute(
        "UPDATE organization_memberships SET role='viewer' "
        "WHERE organization_id='org' AND principal_id='owner'"
    )
    conn.close()
    with assessment_execution_context(context), pytest.raises(PermissionError):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))
    assert core.store.get(job_id) is None



def test_changed_mission_mapping_blocks_job_started(tmp_path):
    core = _assessment_core(tmp_path)
    context = _claim_context(core)
    core.store.mark_engine_v2_execution_job("v2-changed-mission")
    conn = core.store._conn()
    conn.execute(
        "UPDATE assessments SET mission_id='different-mission' WHERE id='assessment'"
    )
    conn.close()
    with assessment_execution_context(context), pytest.raises(PermissionError):
        core.bus.publish(JobStarted(
            job_id="v2-changed-mission", tool_id="fixture", target="192.0.2.10",
        ))
    assert core.store.get("v2-changed-mission") is None


def test_ambiguous_mission_mapping_blocks_job_started(tmp_path):
    core = _assessment_core(tmp_path)
    context = _claim_context(core)
    core.assessment_store.create_organization(Organization("org-2", "Org 2"), "owner-2")
    core.assessment_store.create_assessment(
        Assessment("assessment-2", "org-2", "Assessment 2"), "owner-2",
        mission_id="mission",
    )
    core.store.mark_engine_v2_execution_job("v2-ambiguous")
    with assessment_execution_context(context), pytest.raises(PermissionError):
        core.bus.publish(JobStarted(
            job_id="v2-ambiguous", tool_id="fixture", target="192.0.2.10",
        ))
    assert core.store.get("v2-ambiguous") is None


def test_sensitive_key_rotation_preserves_hmac_lookup_query_shape(tmp_path, monkeypatch):
    old_key = tmp_path / "old-vault.key"
    new_key = tmp_path / "new-vault.key"
    old_key.write_bytes(b"o" * 32)
    new_key.write_bytes(b"n" * 32)
    old_key.chmod(0o600)
    new_key.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(old_key))

    core = _assessment_core(tmp_path / "rotation-workspace")
    job_id = "rotation-bound-job"
    core.store.mark_engine_v2_execution_job(job_id)
    context = _claim_context(core)
    with assessment_execution_context(context):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))

    db_path = core.store.path
    old_lookup = core.store.sensitive_lookup_token(
        "assessment_execution_bindings:job_id", job_id,
    )
    raw = sqlite3.connect(db_path)
    try:
        protected = raw.execute(
            "SELECT job_id,assessment_id,organization_id,mission_id,run_request_id,bound_by "
            "FROM assessment_execution_bindings"
        ).fetchone()
        assert protected is not None
        assert all(value.startswith("whaxon:encrypted-column:") for value in protected)
        assert old_lookup == raw.execute(
            "SELECT job_lookup_key FROM assessment_execution_bindings"
        ).fetchone()[0]
    finally:
        raw.close()

    # Verify the key selected by JobStore and the file passed to rotation refer
    # to the same database key state before exercising the key transition.
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(old_key))
    assert core.store._sensitive_vault().key_id == SensitiveEvidenceVault(
        db_path.parent / "sensitive-evidence", old_key,
    ).key_id
    connection = sqlite3.connect(db_path)
    try:
        assert connection.execute(
            "SELECT key_id FROM sensitive_column_key_state WHERE singleton=1"
        ).fetchone()[0] == core.store._sensitive_vault().key_id
    finally:
        connection.close()
    rotated = rotate_sensitive_database_key(db_path, old_key, new_key)
    assert rotated["cells_reencrypted"] > 0
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(new_key))
    reopened = JobStore(db_path)
    new_lookup = reopened.sensitive_lookup_token(
        "assessment_execution_bindings:job_id", job_id,
    )
    assert new_lookup != old_lookup

    connection = reopened._conn()
    try:
        found = connection.execute(
            "SELECT binding_id,job_id,assessment_id FROM assessment_execution_bindings "
            "WHERE job_lookup_key=?",
            (new_lookup,),
        ).fetchone()
        assert found is not None
        assert found["job_id"] == job_id
        assert found["assessment_id"] == "assessment"
        assert connection.execute(
            "SELECT binding_id FROM assessment_execution_bindings WHERE job_lookup_key=?",
            (old_lookup,),
        ).fetchone() is None
    finally:
        connection.close()

    raw = sqlite3.connect(db_path)
    try:
        stored = raw.execute(
            "SELECT job_id,assessment_id,organization_id,mission_id,run_request_id,bound_by,"
            "job_lookup_key FROM assessment_execution_bindings"
        ).fetchone()
        assert all(value.startswith("whaxon:encrypted-column:") for value in stored[:6])
        assert all(secret not in repr(stored[:6]) for secret in (
            job_id, "assessment", "org", "mission",
        ))
        assert stored[6] == new_lookup
    finally:
        raw.close()

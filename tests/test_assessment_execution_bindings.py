"""Assessment execution job binding gates the first JobStarted event."""
from __future__ import annotations

import json

import pytest

from whaxon.core import Core
from whaxon.core.assessment_records import Assessment, Organization
from whaxon.core.events import JobStarted, assessment_execution_context


def _assessment_core(tmp_path):
    core = Core(tmp_path)
    core.create_mission("mission", "authorized assessment")
    core.assessment_store.create_organization(Organization("org", "Org"), "owner")
    core.assessment_store.create_assessment(
        Assessment("assessment", "org", "Assessment"), "owner",
        mission_id="mission",
    )
    return core


def test_job_started_binds_atomically_before_regular_event_handlers(tmp_path):
    core = _assessment_core(tmp_path)
    job_id = "v2-assessment-job"
    core.store.mark_engine_v2_execution_job(job_id)
    context = {
        "assessment_id": "assessment",
        "organization_id": "org",
        "mission_id": "mission",
        "principal_id": "owner",
        "run_request_id": "run-1",
    }

    with assessment_execution_context(context):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))

    conn = core.store._conn()
    try:
        job = conn.execute("SELECT id,tool,target FROM jobs WHERE id=?", (job_id,)).fetchone()
        binding = conn.execute(
            "SELECT assessment_id,binding_kind FROM assessment_execution_bindings WHERE job_id=?",
            (job_id,),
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
    assert json.loads(event["payload_json"])["run_request_id"] == "run-1"


def test_invalid_assessment_context_blocks_job_started_persistence(tmp_path):
    core = _assessment_core(tmp_path)
    job_id = "v2-denied-job"
    core.store.mark_engine_v2_execution_job(job_id)
    context = {
        "assessment_id": "assessment",
        "organization_id": "org",
        "mission_id": "mission",
        "principal_id": "not-a-member",
        "run_request_id": "run-denied",
    }
    with assessment_execution_context(context), pytest.raises(PermissionError):
        core.bus.publish(JobStarted(
            job_id=job_id, tool_id="fixture", target="192.0.2.10",
        ))
    assert core.store.get(job_id) is None

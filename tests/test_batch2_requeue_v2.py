"""Batch 2 qualification: historical requeue must use the shared V2 lifecycle."""

from __future__ import annotations

import json
from pathlib import Path

from whaxon.core import Core
from whaxon.core.scope import ScopeManager
from whaxon.interfaces.cli import jobs_cmd
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def _scope(path: Path) -> ScopeManager:
    path.write_text(json.dumps({"in_scope": ["127.0.0.1"], "out_scope": []}))
    return ScopeManager(path)


def _core(tmp_path: Path) -> Core:
    core = Core(data_dir=tmp_path)
    core.scope = _scope(tmp_path / "scope.json")
    core.store.create("legacy-echo")
    core.store.set_started("legacy-echo", "echo", "127.0.0.1")
    return core


def test_api_requeue_creates_reviewable_v2_plan_without_dispatch(tmp_path, monkeypatch):
    core = _core(tmp_path)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    client = app.test_client()
    calls = []
    monkeypatch.setattr(core.runner, "run_tool", lambda *a, **k: calls.append((a, k)))

    response = client.post("/api/v2/jobs/legacy-echo/requeue")

    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "proposed"
    assert body["execution_submitted"] is False
    assert body["approval_granted"] is False
    assert body["source_job_id"] == "legacy-echo"
    assert core.store.get_workflow_plan(body["plan_id"]) is not None
    assert calls == []

    approval = client.post(
        f"/api/v2/workflows/{body['plan_id']}/approvals",
        json={
            "task_key": "task-1",
            "approval_id": "approval-requeue",
            "expires_at": 4102444800,
        },
    )
    assert approval.status_code == 200
    assert approval.get_json()["granted"] is True

    monkeypatch.setattr(AsyncRunner, "submit", lambda self, factory: None)
    submitted = client.post(
        f"/api/v2/workflows/{body['plan_id']}/run",
        json={"max_tasks": 1, "max_attempts": 1, "max_concurrency": 1},
    )
    assert submitted.status_code == 202
    assert submitted.get_json()["execution_submitted"] is True
    assert core.workflow_run_request(submitted.get_json()["run_request_id"])["status"] == "queued"


def test_cli_requeue_creates_same_review_boundary_without_dispatch(tmp_path, monkeypatch, capsys):
    core = _core(tmp_path)
    monkeypatch.setattr(jobs_cmd, "Core", lambda data_dir: core)
    calls = []
    monkeypatch.setattr(core.runner, "run_tool", lambda *a, **k: calls.append((a, k)))

    jobs_cmd._requeue(["legacy-echo", "--data", str(tmp_path)])

    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "proposed"
    assert body["execution_submitted"] is False
    assert body["approval_granted"] is False
    assert core.store.get_workflow_plan(body["plan_id"]) is not None
    assert calls == []


def test_requeue_fails_closed_for_out_of_scope_history(tmp_path):
    core = Core(data_dir=tmp_path)
    scope_path = tmp_path / "scope.json"
    scope_path.write_text(json.dumps({"in_scope": [], "out_scope": []}))
    core.scope = ScopeManager(scope_path)
    core.store.create("out-of-scope")
    core.store.set_started("out-of-scope", "echo", "198.51.100.10")

    try:
        core.requeue_job_as_workflow_plan("out-of-scope")
    except ValueError as exc:
        assert "scope" in str(exc).lower()
    else:
        raise AssertionError("out-of-scope history must not create a V2 plan")

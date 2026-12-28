"""Bounded parity for the legacy SMB shares/list adapter surface."""
from __future__ import annotations

import json
import time

import pytest

from whaxon.core import Core
from whaxon.core.workflow import WorkflowPlan
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app


def _core(tmp_path, monkeypatch):
    monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda name: "/usr/bin/" + name)
    monkeypatch.setenv("WHAXON_SMB_PASS", "bounded-test-password")
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(b"0123456789abcdef0123456789abcdef")
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
    core = Core(tmp_path)
    core.create_mission("smb-parity", "bounded SMB read-only parity")
    return core


def test_smb_readonly_proposal_is_bounded_and_has_approval_queue_lifecycle(
    tmp_path, monkeypatch, capsys,
):
    core = _core(tmp_path, monkeypatch)
    assert workflow_main([
        "--data-dir", str(tmp_path), "plan", "propose-smb-readonly",
        "--mission-id", "smb-parity", "--id", "smb-shares-plan",
        "--capability-id", "session.smb.shares", "--target", "127.0.0.1",
        "--inputs-json", '{"username":"alice","port":445}', "--save",
    ]) == 0
    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "proposed"
    assert body["created"] is True
    task = WorkflowPlan.from_dict(core.workflow_plan_details("smb-shares-plan")["plan"]).tasks[0]
    assert task.capability_id == "session.smb.shares"
    assert task.inputs == {"username": "alice", "port": 445}
    assert core.grant_workflow_approval(
        "smb-shares-plan", task.id, "smb-approval", "operator",
        expires_at=time.time() + 3600,
    )
    assert core.authorize_workflow_task_for_plan("smb-shares-plan", task) is True
    queued = core.enqueue_workflow_run("smb-shares-plan", principal_id="operator")
    assert queued["status"] == "queued"
    assert core.workflow_run_queue_summary()["counts"]["queued"] == 1


def test_smb_readonly_cli_and_api_reject_sensitive_operation(tmp_path, monkeypatch, capsys):
    core = _core(tmp_path, monkeypatch)
    with pytest.raises(SystemExit, match="2"):
        workflow_main([
            "--data-dir", str(tmp_path), "plan", "propose-smb-readonly",
            "--mission-id", "smb-parity", "--id", "smb-secret-plan",
            "--capability-id", "session.smb.secretsdump", "--target", "127.0.0.1",
            "--inputs-json", '{"username":"alice","mode":"default_remote"}',
        ])

    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    response = app.test_client().post("/api/v2/workflow-proposals", json={
        "kind": "smb_readonly", "mission_id": "smb-parity", "id": "smb-api-plan",
        "target": "127.0.0.1", "capability_id": "session.smb.list",
        "inputs": {"username": "alice", "share": "public"}, "save": True,
    })
    assert response.status_code == 200
    assert response.get_json()["created"] is True
    blocked = app.test_client().post("/api/v2/workflow-proposals", json={
        "kind": "smb_readonly", "mission_id": "smb-parity", "id": "smb-api-secret",
        "target": "127.0.0.1", "capability_id": "session.smb.secretsdump",
        "inputs": {"username": "alice", "mode": "default_remote"},
    })
    assert blocked.status_code == 200
    assert blocked.get_json()["status"] == "blocked"


def test_smb_readonly_clients_identify_the_legacy_boundary():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    gui = (root / "src/whaxon/interfaces/gui/main_window.py").read_text(encoding="utf-8")
    tui = (root / "src/whaxon/interfaces/tui/screens/workflows.py").read_text(encoding="utf-8")
    assert "shared provider inventory" in gui
    assert "proposed, approved, and queued" in gui
    assert "drain_workflow_run_requests" not in gui
    assert "proposal only; approval and queue are separate" in tui

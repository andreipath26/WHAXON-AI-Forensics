"""Headless parity for the typed MSF network/session operation batch."""
from __future__ import annotations

import json
import time

from whaxon.core import Core
from whaxon.core.workflow import WorkflowPlan
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main


def _provision_vault_key(tmp_path, monkeypatch):
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(b"msf-network-parity-vault-key-32!")
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))


def test_core_registers_all_msf_network_capabilities(tmp_path):
    core = Core(tmp_path)
    expected = {
        "session.msf.portfwd.list", "session.msf.portfwd.add",
        "session.msf.portfwd.remove", "session.msf.pivot.detect",
        "session.msf.routes.list", "session.msf.pivots.detect",
    }
    actual = {
        item.capability_id for item in core.capabilities.list()
        if item.capability_id.startswith("session.msf.")
    }
    assert expected <= actual


def test_cli_proposes_msf_network_plan_without_execution(tmp_path, capsys, monkeypatch):
    _provision_vault_key(tmp_path, monkeypatch)
    core = Core(tmp_path)
    core.create_mission("network-parity", "typed MSF network contract")
    assert workflow_main([
        "--data-dir", str(tmp_path), "plan", "propose-msf-network",
        "--mission-id", "network-parity", "--id", "network-plan",
        "--capability-id", "session.msf.portfwd.list", "--target", "127.0.0.1",
        "--inputs-json", '{"session_id":"1"}',
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "proposed"
    assert result["execution_submitted"] is False
    assert result["plan"]["tasks"][0]["capability_id"] == "session.msf.portfwd.list"


def test_readonly_msf_rpc_catalog_and_cli_lifecycle(tmp_path, capsys, monkeypatch):
    _provision_vault_key(tmp_path, monkeypatch)
    core = Core(tmp_path)
    core.create_mission("msf-readonly", "typed MSF inspection")
    assert workflow_main([
        "--data-dir", str(tmp_path), "plan", "propose-msf-readonly",
        "--mission-id", "msf-readonly", "--id", "msf-plan",
        "--capability-id", "session.msf.version", "--target", "127.0.0.1",
        "--inputs-json", "{}", "--save",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "proposed"
    assert result["created"] is True
    assert core.catalog.get("msf_rpc_readonly").v2_capability_ids[-1] == "session.msf.job.info"
    task = WorkflowPlan.from_dict(core.workflow_plan_details("msf-plan")["plan"]).tasks[0]
    assert core.grant_workflow_approval(
        "msf-plan", task.id, "msf-approval", "operator",
        expires_at=time.time() + 3600,
    )
    assert core.authorize_workflow_task_for_plan("msf-plan", task) is True
    queued = core.enqueue_workflow_run("msf-plan", principal_id="operator")
    assert queued["plan_id"] == "msf-plan"
    assert queued["status"] == "queued"


def test_readonly_msf_rpc_api_proposal_is_inert(tmp_path, monkeypatch):
    _provision_vault_key(tmp_path, monkeypatch)
    from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app

    core = Core(tmp_path)
    core.create_mission("msf-api", "typed MSF inspection")
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    response = app.test_client().post("/api/v2/workflow-proposals", json={
        "kind": "msf_rpc_readonly", "mission_id": "msf-api", "id": "msf-api-plan",
        "target": "127.0.0.1", "capability_id": "session.msf.modules", "inputs": {},
        "save": True,
    })
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "proposed"
    assert body["created"] is True
    assert body["execution_submitted"] is False

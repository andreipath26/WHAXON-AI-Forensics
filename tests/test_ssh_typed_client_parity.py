"""Cross-client parity checks for the typed SSH provider boundary."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from whaxon.core import Core
from whaxon.core.workflow import WorkflowPlan
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main
from whaxon.interfaces.tui.app import WhaxonApp
from whaxon.interfaces.tui.screens.workflows import WorkflowScreen
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app

KEY = b"0123456789abcdef0123456789abcdef"


def _key(tmp_path, monkeypatch):
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(KEY)
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))


def _core(tmp_path, monkeypatch):
    _key(tmp_path, monkeypatch)
    core = Core(tmp_path)
    core.create_mission("ssh-mission", "authorized SSH parity lab")
    core.scope.save({
        "enabled": True, "engagement": "SSH parity lab",
        "in_scope": ["192.0.2.10"], "out_of_scope": [], "notes": "test",
    })
    return core


def test_ssh_legacy_catalog_is_bound_to_typed_provider(tmp_path, monkeypatch):
    core = _core(tmp_path, monkeypatch)
    tool = core.catalog.get("ssh_cmd")
    assert tool is not None
    assert tool.transport == "ssh"
    assert tuple(tool.v2_capability_ids) == (
        "session.ssh.command", "session.ssh.identity",
        "session.ssh.system_info", "session.ssh.hostname",
    )
    rows = {row["capability_id"]: row for row in core.capability_inventory()}
    for capability_id in tool.v2_capability_ids:
        assert rows[capability_id]["provider_id"] == "whaxon.session.command"


def test_catalog_transport_capabilities_match_registered_typed_provider_surface(
    tmp_path, monkeypatch,
):
    core = _core(tmp_path, monkeypatch)
    for tool_id in ("ssh_cmd", "smb_shares", "smb_ls", "wmi_exec"):
        tool = core.catalog.get(tool_id)
        assert tool is not None
        assert tool.v2_capability_ids
        for capability_id in tool.v2_capability_ids:
            manifest = core.providers.manifest_for(capability_id)
            assert manifest.provider_id in {
                "whaxon.session.command", "whaxon.session.smb",
            }


def test_cli_ssh_command_proposal_is_typed_and_inert(tmp_path, monkeypatch, capsys):
    _core(tmp_path, monkeypatch)
    assert workflow_main([
        "--data-dir", str(tmp_path), "plan", "propose-session-command",
        "--mission-id", "ssh-mission", "--id", "ssh-cli-plan",
        "--target", "192.0.2.10", "--transport", "ssh", "--username", "alice",
        "--port", "2222", "--command", "id",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    task = result["plan"]["tasks"][0]
    assert result["execution_submitted"] is False
    assert task["capability_id"] == "session.ssh.command"
    assert task["inputs"] == {"username": "alice", "port": 2222, "command": "id"}


def test_api_ssh_fixed_operation_and_unsupported_operation_are_truthful(tmp_path, monkeypatch):
    core = _core(tmp_path, monkeypatch)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    client = app.test_client()
    response = client.post("/api/v2/workflow-proposals", json={
        "kind": "session_operation", "mission_id": "ssh-mission", "id": "ssh-api-plan",
        "target": "192.0.2.10", "operation": "session.ssh.hostname", "username": "alice",
        "port": 2222, "save": True,
    })
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "proposed"
    assert body["execution_submitted"] is False
    assert body["plan"]["tasks"][0]["inputs"] == {"username": "alice", "port": 2222}

    unsupported = client.post("/api/v2/workflow-proposals", json={
        "kind": "session_operation", "mission_id": "ssh-mission", "id": "ssh-bad-plan",
        "target": "192.0.2.10", "operation": "session.ssh.shell", "username": "alice",
    })
    assert unsupported.status_code == 400
    assert "unsupported fixed session operation" in unsupported.get_json()["error"]


@pytest.mark.asyncio
async def test_tui_ssh_capability_uses_shared_proposal_then_review_lifecycle(tmp_path, monkeypatch):
    app = WhaxonApp(data_dir=_core(tmp_path, monkeypatch).store.path.parent)
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = WorkflowScreen()
        app.push_screen(screen)
        await pilot.pause()
        screen.mission_id = "ssh-mission"
        screen.query_one("#workflow-new-plan-id").value = "ssh-tui-plan"
        screen.query_one("#workflow-capability-id").value = "session.ssh.hostname"
        screen.query_one("#workflow-capability-target").value = "192.0.2.10"
        screen.query_one("#workflow-capability-inputs").value = '{"username":"alice","port":2222}'
        screen._propose_capability_plan()
        saved = app.core.workflow_plan_details("ssh-tui-plan")
        task = WorkflowPlan.from_dict(saved["plan"]).tasks[0]
        assert task.capability_id == "session.ssh.hostname"
        assert task.inputs == {"username": "alice", "port": 2222}
        assert app.core.workflow_approvals("ssh-tui-plan") == []
        assert screen.run_request_id is None


def test_qt_and_tui_keep_ssh_proposal_approval_queue_separate():
    roots = [
        Path(__file__).resolve().parents[1] / "src/whaxon/interfaces/gui/main_window.py",
        Path(__file__).resolve().parents[1] / "src/whaxon/interfaces/tui/screens/workflows.py",
    ]
    for path in roots:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        source = ast.unparse(tree)
        assert "capability_id" in source
        assert "session." in source
        assert "save_workflow_plan" in source
        assert "grant_workflow_approval" in source
        assert "enqueue_workflow_run" in source
        assert "drain_workflow_run_requests" not in source


def test_typed_transport_listings_follow_shared_inventory_and_not_stale_batches(tmp_path, monkeypatch):
    core = _core(tmp_path, monkeypatch)
    expected = {
        row["capability_id"] for row in core.capability_inventory()
        if str(row.get("capability_id", "")).startswith("session.")
    }
    assert {
        "session.msf.version", "session.msf.module.execute", "session.msf.job.stop",
        "session.smb.secretsdump", "session.ssh.hostname", "session.wmi.hostname",
    } <= expected

    root = Path(__file__).resolve().parents[1]
    gui = (root / "src/whaxon/interfaces/gui/main_window.py").read_text(encoding="utf-8")
    tui = (root / "src/whaxon/interfaces/tui/screens/workflows.py").read_text(encoding="utf-8")
    assert 'capability_id.startswith("session.")' in gui
    assert "wanted =" not in gui
    assert "proposal only; approval and queue are separate" in tui

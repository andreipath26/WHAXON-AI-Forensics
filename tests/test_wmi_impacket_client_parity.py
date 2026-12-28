"""WMI/Impacket catalog and proposal clients share the typed contract."""
from __future__ import annotations

import json

from whaxon.core import Core
from whaxon.core.session_v2 import CommandSessionCapabilityProvider
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main
from whaxon.interfaces.web.server import AsyncRunner, JobRegistry, create_app

FIXED_WMI = (
    ("session.wmi.identity", "whoami"),
    ("session.wmi.system_info", "systeminfo"),
    ("session.wmi.hostname", "hostname"),
)


def _core(tmp_path, monkeypatch):
    monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda name: "/usr/bin/" + name)
    monkeypatch.setenv("WHAXON_WMI_PASS", "typed-test-password")
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(b"wmi-client-parity-vault-key-32!!")
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
    core = Core(tmp_path)
    core.create_mission("wmi-parity", "typed WMI parity")
    return core


def _fixed_inputs():
    return {
        "username": "alice",
        "port": 445,
        "rpc_port_min": 49152,
        "rpc_port_max": 49200,
    }


def test_impacket_contract_resolves_fixed_wmi_operations_without_command_inputs():
    from whaxon.core.impacket_v2 import operation_for_name

    for capability_id, _command in FIXED_WMI:
        operation = operation_for_name(capability_id)
        assert operation.capability_id == capability_id
        assert operation.executable == "impacket-wmiexec"
        assert operation.operation_id.startswith("wmiexec.")


def test_cli_and_api_propose_the_same_fixed_wmi_contract(tmp_path, monkeypatch, capsys):
    core = _core(tmp_path, monkeypatch)
    app = create_app(core, JobRegistry(core), AsyncRunner(core))
    app.config["TESTING"] = True
    client = app.test_client()

    for index, (capability_id, _command) in enumerate(FIXED_WMI):
        cli_args = [
            "--data-dir", str(tmp_path), "plan", "propose-session-operation",
            "--mission-id", "wmi-parity", "--id", f"cli-{index}",
            "--operation", capability_id, "--target", "127.0.0.1",
            "--username", "alice", "--port", "445", "--rpc-port-min", "49152",
            "--rpc-port-max", "49200",
        ]
        assert workflow_main(cli_args) == 0
        cli = json.loads(capsys.readouterr().out)
        api_response = client.post("/api/v2/workflow-proposals", json={
            "kind": "session_operation", "mission_id": "wmi-parity",
            "id": f"api-{index}", "target": "127.0.0.1",
            "operation": capability_id, **_fixed_inputs(),
        })
        assert api_response.status_code == 200
        api = api_response.get_json()
        for proposal in (cli, api):
            task = proposal["plan"]["tasks"][0]
            assert proposal["status"] == "proposed"
            assert task["capability_id"] == capability_id
            assert task["inputs"] == _fixed_inputs()
            assert "command" not in task["inputs"]
            assert proposal["execution_submitted"] is False
            assert proposal["approval_granted"] is False
        assert cli["plan"]["tasks"][0]["inputs"] == api["plan"]["tasks"][0]["inputs"]


def test_fixed_wmi_provider_rejects_command_and_unbounded_dcom_inputs(tmp_path, monkeypatch):
    core = _core(tmp_path, monkeypatch)
    provider = next(
        item for item in core._provider_candidates
        if isinstance(item, CommandSessionCapabilityProvider)
    )
    manifest = provider.registry.list(CommandSessionCapabilityProvider.WMI_IDENTITY)[0]
    from whaxon.core.workflow import WorkflowTask

    base = _fixed_inputs()
    for inputs in ({**base, "command": "whoami"}, {
        **base, "rpc_port_min": 49151, "rpc_port_max": 65535,
    }):
        task = WorkflowTask(
            id="wmi-task", capability_id=manifest.capability_id,
            target="127.0.0.1", inputs=inputs,
            permissions=manifest.permissions, impact=manifest.impact,
        )
        try:
            provider.resolve_task(task)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe fixed WMI inputs were accepted")

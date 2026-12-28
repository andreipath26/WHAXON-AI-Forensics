"""Headless parity for the typed MSF network/session operation batch."""
from __future__ import annotations

import json

from whaxon.core import Core
from whaxon.interfaces.cli.workflow_cmd import main as workflow_main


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
    key_file = tmp_path / "sensitive-vault.key"
    key_file.write_bytes(b"msf-network-parity-vault-key-32!")
    key_file.chmod(0o600)
    monkeypatch.setenv("WHAXON_SENSITIVE_VAULT_KEY_FILE", str(key_file))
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

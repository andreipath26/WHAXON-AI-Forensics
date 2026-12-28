"""Focused contract tests for the bounded typed transport parity surface."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from whaxon.core.capabilities import CapabilityRegistry
from whaxon.core.session_v2 import CommandSessionCapabilityProvider
from whaxon.core.workflow import WorkflowTask


def _provider():
    registry = CapabilityRegistry()
    return CommandSessionCapabilityProvider(
        store=SimpleNamespace(), registry=registry, scope=SimpleNamespace(),
        runner=SimpleNamespace(),
    )


@pytest.mark.parametrize("capability_id, transport, command", [
    (CommandSessionCapabilityProvider.SSH_IDENTITY, "ssh", "id"),
    (CommandSessionCapabilityProvider.SSH_SYSTEM_INFO, "ssh", "uname -a"),
    (CommandSessionCapabilityProvider.SSH_HOSTNAME, "ssh", "hostname"),
    (CommandSessionCapabilityProvider.WMI_IDENTITY, "wmi", "whoami"),
    (CommandSessionCapabilityProvider.WMI_SYSTEM_INFO, "wmi", "systeminfo"),
    (CommandSessionCapabilityProvider.WMI_HOSTNAME, "wmi", "hostname"),
])
def test_fixed_transport_manifests_are_declared_and_command_free(
    capability_id, transport, command,
):
    provider = _provider()
    manifest = next(item for item in provider.bindings() if item.capability_id == capability_id)
    assert manifest.transports == (transport,)
    assert "command" not in manifest.input_schema["properties"]
    assert "command" not in manifest.input_schema.get("required", ())
    assert command in manifest.limitations[0]
    assert manifest.permissions == ("session.inspect",)
    assert manifest.impact == "moderate"


@pytest.mark.parametrize("capability_id, inputs", [
    (CommandSessionCapabilityProvider.SSH_IDENTITY, {"username": "alice", "port": 22}),
    (CommandSessionCapabilityProvider.WMI_IDENTITY, {
        "username": "alice", "port": 445, "rpc_port_min": 49152,
        "rpc_port_max": 49200,
    }),
])
def test_fixed_transport_resolver_rejects_caller_command(capability_id, inputs):
    provider = _provider()
    manifest = provider.registry.list(capability_id)[0]
    task = WorkflowTask(
        id="task-1", capability_id=capability_id, target="192.0.2.10",
        inputs={**inputs, "command": "id; uname -a"},
        permissions=manifest.permissions, impact=manifest.impact,
    )
    with pytest.raises(ValueError, match="unexpected session command input"):
        provider.resolve_task(task)


def test_fixed_transport_resolver_accepts_only_manifest_inputs(monkeypatch):
    provider = _provider()
    manifest = provider.registry.list(CommandSessionCapabilityProvider.SSH_IDENTITY)[0]
    monkeypatch.setattr("whaxon.core.session_v2.shutil.which", lambda _name: "/bin/ssh")
    task = WorkflowTask(
        id="task-1", capability_id=manifest.capability_id, target="192.0.2.10",
        inputs={"username": "alice", "port": 22},
        permissions=manifest.permissions, impact=manifest.impact,
    )
    resolved = provider.resolve_task(task, require_installed=True)
    assert resolved.manifest.capability_id == manifest.capability_id


def test_fixed_operation_set_contains_no_free_form_operation():
    assert CommandSessionCapabilityProvider.FIXED_OPERATIONS
    assert CommandSessionCapabilityProvider.SSH not in CommandSessionCapabilityProvider.FIXED_OPERATIONS
    assert CommandSessionCapabilityProvider.WMI not in CommandSessionCapabilityProvider.FIXED_OPERATIONS

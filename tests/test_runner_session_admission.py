"""Engine V2 admission boundary for public session transport dispatch."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from whaxon.core.events import EventBus
from whaxon.core.runner import ToolRunner
from whaxon.core.scope import ScopeMatch
from whaxon.core.workflow import WorkflowTask


class _Catalog:
    def get(self, tool_id):
        tools = {
            "msf_sysinfo": {"transport": "msf_session", "command": "sysinfo"},
            "ssh_cmd": {"transport": "ssh", "command": "{command}"},
            "smb_shares": {"transport": "smb", "command": "{command}"},
            "wmi_exec": {"transport": "wmi", "command": "{command}"},
        }
        item = tools.get(tool_id)
        return SimpleNamespace(id=tool_id, **item) if item else None


class _Scope:
    def check_for_execution(self, _target):
        return ScopeMatch(True, "test", "test")


def _task(capability_id: str) -> WorkflowTask:
    task = WorkflowTask(
        id="task-1", capability_id=capability_id, target="10.0.0.5",
        inputs={}, permissions=("session.command",), impact="critical",
    )
    object.__setattr__(task, "_plan_id", "plan-1")
    object.__setattr__(task, "_attempt_id", "attempt-1")
    return task


@pytest.mark.parametrize("tool_id", ["msf_sysinfo", "ssh_cmd", "smb_shares", "wmi_exec"])
def test_public_session_dispatch_denies_bare_legacy_call(tool_id):
    runner = ToolRunner(EventBus(), catalog=_Catalog(), scope=_Scope())
    with pytest.raises(RuntimeError, match="scheduler-owned Engine V2 task"):
        asyncio.run(runner.run_in_session(tool_id, "session-id"))


@pytest.mark.parametrize(
    ("tool_id", "capability_id"),
    [
        ("msf_sysinfo", "session.msf.sysinfo"),
        ("ssh_cmd", "session.ssh.command"),
        ("smb_shares", "session.smb.shares"),
        ("wmi_exec", "session.wmi.command"),
    ],
)
def test_session_dispatch_rejects_missing_scheduler_attempt(tool_id, capability_id):
    runner = ToolRunner(EventBus(), catalog=_Catalog(), scope=_Scope())
    task = WorkflowTask(
        id="task-1", capability_id=capability_id, target="10.0.0.5",
        inputs={}, permissions=("session.command",), impact="critical",
    )
    with pytest.raises(RuntimeError, match="active workflow attempt"):
        asyncio.run(runner.run_in_session(tool_id, "session-id", task_context=task))


def test_session_dispatch_rejects_capability_transport_mismatch():
    runner = ToolRunner(EventBus(), catalog=_Catalog(), scope=_Scope())
    with pytest.raises(RuntimeError, match=r"requires session\.ssh\.command"):
        asyncio.run(
            runner.run_in_session(
                "ssh_cmd", "ssh:user@10.0.0.5", task_context=_task("session.wmi.command"),
            )
        )

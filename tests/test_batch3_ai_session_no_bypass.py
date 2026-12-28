"""Batch 3 Slice C: AI and session execution must have explicit gates."""

from __future__ import annotations

import ast
import asyncio
from collections import Counter
from pathlib import Path

from whaxon.ai import Action, ActionResult, Agent, Executor, ExecutorLimits, NullProvider

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "whaxon"


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else None
    return None


class _CallInventory(ast.NodeVisitor):
    def __init__(self, path: str, names: set[str]) -> None:
        self.path = path
        self.names = names
        self.classes: list[str] = []
        self.functions: list[str] = []
        self.calls: Counter[tuple[str, str, str]] = Counter()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(node.name)
        self.generic_visit(node)
        self.classes.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.functions.append(node.name)
        self.generic_visit(node)
        self.functions.pop()

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_Call(self, node: ast.Call) -> None:
        name = _dotted(node.func)
        if name in self.names:
            owner = ".".join((*self.classes, *self.functions))
            self.calls[(self.path, owner, name)] += 1
        self.generic_visit(node)


def _inventory(paths: tuple[str, ...], names: set[str]) -> Counter[tuple[str, str, str]]:
    result: Counter[tuple[str, str, str]] = Counter()
    for relative in paths:
        path = SRC / relative
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        visitor = _CallInventory(relative, names)
        visitor.visit(tree)
        result.update(visitor.calls)
    return result


def test_ai_and_session_effect_callsites_are_an_explicit_inventory():
    actual = _inventory(
        ("ai/executor.py", "core/ai_bridge.py", "core/session_v2.py"),
        {"self.run_tool", "self.run_in_session", "core.runner.run_tool",
         "core.runner.run_in_session", "self.runner.run_in_session",
         "self.runner._run_secretsdump_session", "self.runner._run_smb_session",
         "self.msf.session_exec", "self.runner.execute_session_transport"},
    )
    expected = Counter({
        ("core/session_v2.py", "MsfSessionCapabilityProvider.dispatch", "self.runner.execute_session_transport"): 1,
        ("core/session_v2.py", "SmbSessionCapabilityProvider.dispatch", "self.runner.execute_session_transport"): 2,
        ("core/session_v2.py", "CommandSessionCapabilityProvider.dispatch", "self.runner.execute_session_transport"): 1,
    })
    assert actual == expected, (
        "AI/session execution callsites changed. Classify every addition or removal "
        "before changing this Batch 3 inventory. "
        f"unexpected={actual - expected}; missing={expected - actual}"
    )


def test_ai_bridge_has_no_direct_runner_execution_bridge():
    path = SRC / "core" / "ai_bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    direct = [
        _dotted(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _dotted(node.func) in {"core.runner.run_tool", "core.runner.run_in_session"}
    ]
    assert direct == []


def test_ai_executor_has_no_direct_runner_execution_bridge():
    path = SRC / "ai" / "executor.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    direct = [
        _dotted(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _dotted(node.func) in {"self.run_tool", "self.run_in_session"}
    ]
    assert direct == []


def test_session_provider_dispatches_gate_before_effect():
    path = SRC / "core" / "session_v2.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    dispatches = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "dispatch"
    ]
    assert len(dispatches) == 3
    effects = {
        "self.msf.is_up", "self.runner.execute_session_transport",
        "self.runner.run_in_session", "asyncio.to_thread",
    }
    for dispatch in dispatches:
        calls = [
            (_dotted(node.func), node.lineno)
            for node in ast.walk(dispatch) if isinstance(node, ast.Call)
        ]
        resolve_lines = [line for name, line in calls if name == "self.resolve_task"]
        scope_lines = [line for name, line in calls if name == "self.scope.check_for_execution"]
        effect_lines = [line for name, line in calls if name in effects]
        assert resolve_lines and scope_lines and effect_lines, dispatch.lineno
        assert max(resolve_lines[0], scope_lines[0]) < min(effect_lines), dispatch.lineno


def test_ai_executor_rejects_closed_session_before_injected_effect():
    calls: list[tuple[str, str, str]] = []

    async def run_in_session(tool_id, session_id, job_id):
        calls.append((tool_id, session_id, job_id))
        return "unexpected"

    class RejectingExecutionService:
        async def submit_action(self, action, *, goal, job_id_prefix, step, phase):
            calls.append((action.tool_id or "", action.session_id or "", job_id_prefix))
            return ActionResult(action=action, ok=False, error="unexpected execution")

    executor = Executor(
        agent=Agent(provider=NullProvider()),
        catalog_lookup=lambda tool_id: {"id": tool_id, "transport": "msf_session"},
        scope_check=lambda _target: (True, ""),
        execution_service=RejectingExecutionService(),
        session_check=lambda _session_id: False,
        get_findings=lambda _job_id: [],
        get_job=lambda _job_id: {},
        catalog_all=lambda: [{"id": "msf_sysinfo", "transport": "msf_session"}],
        scope_summary=lambda: {"enabled": True},
        limits=ExecutorLimits(max_steps=1),
    )
    executor.agent.next_action = lambda *args, **kwargs: Action.run_in_session(
        "msf_sysinfo", "3", rationale="test", confidence=1.0, ai_source="test",
    )

    history = asyncio.run(executor.run("inspect 127.0.0.1"))

    assert history[0].ok is False
    assert "session 3 not found" in history[0].error
    assert calls == []


def test_ai_backends_do_not_call_unbrokered_urlopen():
    backend_root = SRC / "ai" / "providers" / "backends"
    for path in backend_root.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        direct = [
            _dotted(node.func) for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _dotted(node.func) == "urllib.request.urlopen"
        ]
        assert direct == [], f"{path} bypasses the provider broker"

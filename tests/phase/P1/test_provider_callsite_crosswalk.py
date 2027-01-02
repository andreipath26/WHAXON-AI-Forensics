"""Executable S6 provider/client call-site crosswalk regressions.

These checks keep the authorization boundary attached to the real dispatch seams,
not only to isolated helper tests.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _text(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _tree(relative: str) -> ast.Module:
    return ast.parse(_text(relative), filename=relative)


def _function(tree: ast.Module, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"{name} was not found")


def test_privileged_uid_publishers_use_the_shared_fail_closed_writer():
    for relative, constant in (
        ("src/whaxon/core/provider_egress_service.py", "BROKER_UID_PATH"),
        ("src/whaxon/core/network_confinement_service.py", "SERVICE_UID_PATH"),
    ):
        source = _text(relative)
        assert "_write_trusted_uid_file" in source
        assert f"_write_trusted_uid_file({constant}, os.geteuid())" in source
        assert f"{constant}).write_text" not in source


def test_catalog_dispatch_carries_scheduler_task_into_runner():
    source = _text("src/whaxon/core/providers.py")
    tree = _tree("src/whaxon/core/providers.py")
    dispatch = _function(tree, "dispatch")
    calls = [
        node for node in ast.walk(dispatch)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run_tool"
    ]
    assert calls, "catalog dispatch must have a runner run_tool seam"
    assert any(
        any(keyword.arg == "task_context" for keyword in call.keywords)
        for call in calls
    )
    assert '"task_context": task' in source


def test_runner_network_and_session_seams_require_scheduler_context():
    source = _text("src/whaxon/core/runner.py")
    tree = _tree("src/whaxon/core/runner.py")
    for name in ("run_nemesis", "run_in_session"):
        function = _function(tree, name)
        assert any(
            isinstance(node, ast.Compare)
            and "task_context" in ast.unparse(node)
            for node in ast.walk(function)
        ), f"{name} must check task_context before remote execution"
    assert "V2 network execution requires scheduler-owned attempt context" in source
    assert "session transport execution requires a scheduler-owned Engine V2 task" in source

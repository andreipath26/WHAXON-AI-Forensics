"""The Qt client is a durable Engine V2 workflow client only."""
from __future__ import annotations

import ast
from pathlib import Path

from whaxon.interfaces.legacy_execution import legacy_gui_execution_enabled


def _gui_ast():
    source = Path(__file__).resolve().parents[1] / "src/whaxon/interfaces/gui/main_window.py"
    return ast.parse(source.read_text(encoding="utf-8"))


def test_legacy_gui_execution_is_retired_even_with_stale_environment_flag(monkeypatch):
    for value in ("1", "true", "YES", " true ", "", "false", "on"):
        monkeypatch.setenv("WHAXON_LEGACY_GUI_EXECUTION_ENABLED", value)
        assert legacy_gui_execution_enabled() is False


def test_gui_has_no_legacy_toolrunner_dispatch_surface():
    module = _gui_ast()
    calls = [node for node in ast.walk(module) if isinstance(node, ast.Call)]
    assert not any(
        isinstance(node.func, ast.Attribute)
        and node.func.attr in {"run_tool", "run_in_session", "cancel"}
        for node in calls
    )


def test_gui_run_action_submits_durable_v2_workflow():
    module = _gui_ast()
    run_selected = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.FunctionDef) and node.name == "_run_selected"
    )
    source = ast.unparse(run_selected)
    assert "_propose_tool_workflow" in source
    assert "create_task" in source


def test_gui_cancel_uses_durable_workflow_request_boundary():
    module = _gui_ast()
    cancel_async = next(
        node for node in ast.walk(module)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_cancel_job_async"
    )
    source = ast.unparse(cancel_async)
    assert "cancel_workflow_run_request" in source
    assert "runner.cancel" not in source

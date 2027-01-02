from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("phase_guard", ROOT / "scripts" / "phase_guard.py")
assert SPEC and SPEC.loader
phase_guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(phase_guard)


def test_control_has_one_active_phase_and_future_phases_are_blocked() -> None:
    control = json.loads((ROOT / "docs/PHASE_CONTROL.json").read_text())
    assert phase_guard.validate_control(control) == []
    assert control["active_phase"] == "P1"
    assert control["phases"]["P0"]["status"] == "CLOSED"
    assert control["phases"]["P2"]["status"] == "BLOCKED"


def test_future_phase_path_is_rejected() -> None:
    control = json.loads((ROOT / "docs/PHASE_CONTROL.json").read_text())
    errors = phase_guard.check_paths(control, "P1", ["src/whaxon/core/session_v2.py"])
    assert errors
    assert "P1" in errors[0]


def test_current_phase_paths_are_allowed() -> None:
    control = json.loads((ROOT / "docs/PHASE_CONTROL.json").read_text())
    assert phase_guard.check_paths(control, "P1", ["docs/roadmap/implementation-ledger.json"]) == []


def test_invalid_control_with_two_active_phases_is_rejected() -> None:
    control = json.loads((ROOT / "docs/PHASE_CONTROL.json").read_text())
    control["phases"]["P2"]["status"] = "ACTIVE"
    assert any("exactly one phase" in error for error in phase_guard.validate_control(control))


def test_ledger_is_authoritative_and_synchronized() -> None:
    control = json.loads((ROOT / "docs/PHASE_CONTROL.json").read_text())
    ledger = json.loads((ROOT / "docs/roadmap/implementation-ledger.json").read_text())
    assert phase_guard.validate_ledger_sync(control, ledger) == []
    assert ledger["ledger_authority"]["active_phase"] == "P1"
    assert ledger["delivery_phases"]["phases"]["P0"]["status"] == "CLOSED"

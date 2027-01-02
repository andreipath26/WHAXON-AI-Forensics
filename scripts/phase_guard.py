#!/usr/bin/env python3
"""Enforce WHAXON's one-active-phase, no-skip delivery policy."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CONTROL = ROOT / "docs" / "PHASE_CONTROL.json"
LEDGER = ROOT / "docs" / "roadmap" / "implementation-ledger.json"
PHASE_RE = re.compile(r"(?<![A-Z0-9])P([0-8])(?![A-Z0-9])", re.IGNORECASE)


def load_ledger() -> dict[str, Any]:
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def validate_ledger_sync(control: dict[str, Any], ledger: dict[str, Any] | None = None) -> list[str]:
    ledger = ledger or load_ledger()
    errors: list[str] = []
    authority = ledger.get("ledger_authority", {})
    delivery = ledger.get("delivery_phases", {})
    if authority.get("active_phase") != control.get("active_phase"):
        errors.append("ledger authority active_phase disagrees with phase control")
    if authority.get("phase_order") != control.get("phase_order"):
        errors.append("ledger authority phase_order disagrees with phase control")
    if delivery.get("active_phase") != control.get("active_phase"):
        errors.append("ledger delivery_phases active_phase disagrees with phase control")
    for phase in control.get("phase_order", []):
        if control.get("phases", {}).get(phase, {}).get("status") != delivery.get("phases", {}).get(phase, {}).get("status"):
            errors.append(f"ledger phase {phase} status disagrees with phase control")
    return errors


def load_control() -> dict[str, Any]:
    control = json.loads(CONTROL.read_text(encoding="utf-8"))
    errors = validate_ledger_sync(control)
    if errors:
        raise ValueError("; ".join(errors))
    return control


def phase_id(value: str) -> str:
    value = value.upper()
    if value not in {f"P{i}" for i in range(9)}:
        raise ValueError(f"invalid delivery phase: {value}")
    return value


def validate_control(control: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    order = control.get("phase_order")
    phases = control.get("phases")
    if order != [f"P{i}" for i in range(9)] or not isinstance(phases, dict):
        errors.append("phase order must be exactly P0 through P8")
        return errors
    active = [p for p in order if phases.get(p, {}).get("status") == "ACTIVE"]
    if len(active) != 1:
        errors.append(f"exactly one phase must be ACTIVE; found {active}")
    if control.get("active_phase") not in order:
        errors.append("active_phase is not in phase_order")
    elif active and control["active_phase"] != active[0]:
        errors.append("active_phase disagrees with phase status")
    active_index = order.index(control.get("active_phase")) if control.get("active_phase") in order else 0
    for index, phase in enumerate(order):
        status = phases.get(phase, {}).get("status")
        expected = "CLOSED" if index < active_index else "ACTIVE" if index == active_index else "BLOCKED"
        if status != expected:
            errors.append(f"{phase} must be {expected}, found {status!r}")
        if not phases.get(phase, {}).get("exit_requirements"):
            errors.append(f"{phase} has no exit requirements")
    return errors


def git_paths(base: str | None) -> list[str]:
    if base:
        command = ["git", "diff", "--name-only", f"{base}...HEAD"]
    else:
        command = ["git", "diff", "--name-only", "HEAD"]
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=True)
    paths = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    result = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=ROOT, text=True, capture_output=True, check=True,
    )
    paths.update(line.strip() for line in result.stdout.splitlines() if line.strip())
    return sorted(paths)


def matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix)


def manifest_paths(phase: str) -> set[str]:
    directory = ROOT / "docs" / "phase-work" / phase
    paths: set[str] = set()
    for manifest_path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("phase") != phase:
            raise ValueError(f"{manifest_path}: manifest phase does not match {phase}")
        if manifest.get("status") != "ACTIVE":
            raise ValueError(f"{manifest_path}: active-phase manifest must have status ACTIVE")
        if not manifest.get("requirement_ids") or not manifest.get("owned_paths"):
            raise ValueError(f"{manifest_path}: requirement_ids and owned_paths are required")
        paths.update(manifest["owned_paths"])
    return paths


def declared_phases() -> set[str]:
    values: set[str] = set()
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=ROOT, text=True, capture_output=True, check=True).stdout
    commit = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=ROOT, text=True, capture_output=True, check=True).stdout
    sources = (branch, commit, os.environ.get("GITHUB_HEAD_REF", ""), os.environ.get("GITHUB_REF_NAME", ""), os.environ.get("PHASE_BRANCH", ""))
    for source in sources:
        values.update(f"P{m.group(1)}" for m in PHASE_RE.finditer(source))
    return values


def check_paths(control: dict[str, Any], phase: str, paths: list[str]) -> list[str]:
    errors: list[str] = []
    current = control["phases"][phase]
    allowed = [*control["shared_control_paths"], *current["allowed_path_prefixes"]]
    owned = manifest_paths(phase)
    for path in paths:
        if not any(matches(path, prefix) for prefix in allowed):
            errors.append(f"{path}: not owned by active phase {phase}")
        elif not any(matches(path, prefix) for prefix in control["shared_control_paths"]):
            if not any(matches(path, prefix) for prefix in owned):
                errors.append(f"{path}: not declared in a {phase} work manifest")
    return errors


def check(args: argparse.Namespace) -> int:
    control = load_control()
    errors = validate_control(control)
    active = control.get("active_phase")
    requested = phase_id(args.phase) if args.phase else active
    if requested != active:
        errors.append(f"requested {requested}, but only active phase {active} may be worked")
    if control.get("phases", {}).get(requested, {}).get("status") != "ACTIVE":
        errors.append(f"{requested} is not ACTIVE")
    declared = declared_phases()
    if len(declared) > 1:
        errors.append(f"branch/commit declares multiple delivery phases: {sorted(declared)}")
    if args.require_declaration and declared != {active}:
        errors.append(f"pull requests must declare exactly the active phase {active}; found {sorted(declared)}")
    errors.extend(check_paths(control, active, git_paths(args.base)))
    if errors:
        for error in errors:
            print(f"PHASE GUARD: {error}", file=sys.stderr)
        return 1
    print(f"PHASE GUARD: PASS — only {active} is active and all changed paths are owned by it")
    return 0


def advance(args: argparse.Namespace) -> int:
    control = load_control()
    errors = validate_control(control)
    source = phase_id(args.source)
    target = phase_id(args.target)
    order = control["phase_order"]
    if target != order[order.index(source) + 1] if source != order[-1] else True:
        errors.append(f"transitions must advance exactly one step: {source} -> {target}")
    if control.get("active_phase") != source or control["phases"][source].get("status") != "ACTIVE":
        errors.append(f"{source} is not the active phase")
    evidence_path = (ROOT / args.evidence).resolve()
    if not evidence_path.is_relative_to(ROOT) or not evidence_path.is_file():
        errors.append(f"evidence file does not exist inside repository: {args.evidence}")
    else:
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        required = ("phase", "candidate_sha", "checks", "deployment_readiness", "limitations", "reviewer")
        for key in required:
            if not evidence.get(key):
                errors.append(f"evidence missing {key}")
        if evidence.get("phase") != source or evidence.get("deployment_readiness") != "PASS":
            errors.append("evidence must be for the source phase and deployment_readiness=PASS")
        if not re.fullmatch(r"[0-9a-f]{40}", str(evidence.get("candidate_sha", ""))):
            errors.append("evidence candidate_sha must be a full 40-character commit SHA")
        if any(check.get("status") != "PASS" for check in evidence.get("checks", []) if isinstance(check, dict)):
            errors.append("every evidence check must have status PASS")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, capture_output=True, check=True).stdout.strip()
        if evidence.get("candidate_sha") != head:
            errors.append("evidence candidate_sha must equal the current HEAD")
    ledger_path = ROOT / "docs" / "roadmap" / "implementation-ledger.json"
    if source != "P0" and ledger_path.is_file():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        workstreams = set(control["phases"][source].get("acceptance_workstreams", control["phases"][source].get("workstreams", [])))
        rows = [row for row in ledger.get("items", []) if workstreams.intersection(row.get("workstreams", []))]
        if not rows:
            errors.append(f"no roadmap ledger rows are assigned to {source}")
        else:
            unaccepted = [row.get("id") for row in rows if row.get("acceptance_status") != "accepted"]
            if unaccepted:
                errors.append(f"{source} has unaccepted roadmap rows: {', '.join(unaccepted[:12])}")
    status_path = ROOT / "docs" / "RELEASE_ACCEPTANCE_STATUS.json"
    if source != "P0" and status_path.is_file():
        status = json.loads(status_path.read_text(encoding="utf-8"))
        required_gates = set(control["phases"][source].get("gates", []))
        gate_rows = {row.get("id"): row for group in ("engine_gates", "ui_gates") for row in status.get(group, [])}
        missing = [gate for gate in required_gates if gate in gate_rows and gate_rows[gate].get("classification") not in {"ACCEPTED", "CLOSED", "PASS"}]
        if missing:
            errors.append(f"{source} has unaccepted release gates: {', '.join(sorted(missing))}")
    worktree = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT, text=True, capture_output=True, check=True).stdout.strip()
    if worktree:
        errors.append("phase transition requires a clean candidate worktree")
    if errors:
        for error in errors:
            print(f"PHASE ADVANCE: {error}", file=sys.stderr)
        return 1
    control["phases"][source]["status"] = "CLOSED"
    control["phases"][target]["status"] = "ACTIVE"
    control["active_phase"] = target
    control["last_transition"] = {"from": source, "to": target, "evidence": args.evidence, "candidate_sha": evidence["candidate_sha"]}
    ledger = load_ledger()
    ledger.setdefault("ledger_authority", {})["active_phase"] = target
    delivery = ledger.setdefault("delivery_phases", {})
    delivery["active_phase"] = target
    delivery["last_transition"] = control["last_transition"]
    for phase in order:
        delivery.setdefault("phases", {}).setdefault(phase, {})["status"] = control["phases"][phase]["status"]
    ledger.setdefault("current_status", {})["active_delivery_phase"] = target
    CONTROL.write_text(json.dumps(control, indent=2) + "\n", encoding="utf-8")
    LEDGER.write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
    print(f"PHASE ADVANCE: {source} closed; {target} active")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    status = sub.add_parser("status")
    status.set_defaults(func=lambda _args: (print(json.dumps(load_control(), indent=2)) or 0))
    validate = sub.add_parser("validate")
    def validate_command(_args: argparse.Namespace) -> int:
        errors = validate_control(load_control())
        if errors:
            for error in errors:
                print(f"PHASE CONTROL: {error}", file=sys.stderr)
            return 1
        print("PHASE CONTROL: PASS")
        return 0
    validate.set_defaults(func=validate_command)
    guarded = sub.add_parser("check")
    guarded.add_argument("--phase")
    guarded.add_argument("--base")
    guarded.add_argument("--require-declaration", action="store_true")
    guarded.set_defaults(func=check)
    move = sub.add_parser("advance")
    move.add_argument("--from", dest="source", required=True)
    move.add_argument("--to", dest="target", required=True)
    move.add_argument("--evidence", required=True)
    move.set_defaults(func=advance)
    args = parser.parse_args()
    try:
        return int(args.func(args))
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.CalledProcessError) as exc:
        print(f"PHASE GUARD: ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

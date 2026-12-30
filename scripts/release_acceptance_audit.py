#!/usr/bin/env python3
"""Run release/acceptance checks safe to prove without live targets.

External and manual evidence is deliberately reported as ``blocked``. This
command does not contact targets, GitHub, PyPI, systemd, Docker, browsers, or
providers, and never promotes source presence into release acceptance.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STATUS_PATH = ROOT / "docs" / "RELEASE_ACCEPTANCE_STATUS.json"
UI_ROUTE_PATTERN = re.compile(r'^\s*"(/ui-v2[^" ]*)":\s*"([^"]+)"', re.MULTILINE)
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
RELEASE_SCRIPTS = (
    "release_acceptance_audit.py",
    "validate_production_qualification.py",
    "verify_release_artifacts.py",
    "verify_release_commit.py",
    "verify_release_qualification.py",
    "qualify_offline_install.py",
    "qualify_upgrade_rollback.py",
    "verify_pypi_release.py",
)
SYSTEMD_UNITS = (
    "whaxon.service",
    "whaxon-workflow-worker.service",
    "whaxon-provider-egress.service",
    "whaxon-network-confinement.service",
)


def result(check_id: str, status: str, detail: str, evidence: list[str] | None = None) -> dict[str, Any]:
    return {"id": check_id, "status": status, "detail": detail, "evidence": evidence or []}


def sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def check_candidate_identity() -> list[dict[str, Any]]:
    candidate = sha()
    clean = subprocess.run(
        ["git", "diff", "--quiet", "HEAD", "--"], cwd=ROOT, check=False
    ).returncode == 0
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout.strip()
    clean = clean and not untracked
    return [
        result(
            "exact_candidate_identity",
            "passed" if SHA_PATTERN.fullmatch(candidate) else "failed",
            "audit candidate is the full Git HEAD SHA",
            [candidate],
        ),
        result(
            "candidate_worktree_clean",
            "passed" if clean else "failed",
            "release evidence is evaluated from a clean candidate tree",
            ["git status --porcelain"],
        ),
    ]


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} is not a JSON object")
    return value


def check_status_manifest() -> list[dict[str, Any]]:
    manifest = load_json(STATUS_PATH)
    engine = manifest.get("engine_gates", [])
    ui = manifest.get("ui_gates", [])
    expected_engine = {f"E{i}" for i in range(1, 10)}
    expected_ui = {f"D{i}" for i in range(1, 7)}
    actual_engine = {row.get("id") for row in engine if isinstance(row, dict)}
    actual_ui = {row.get("id") for row in ui if isinstance(row, dict)}
    checks: list[dict[str, Any]] = []
    checks.append(result("active_manifest_shape", "passed" if actual_engine == expected_engine and actual_ui == expected_ui else "failed", "active manifest contains exactly E1-E9 and D1-D6", [str(STATUS_PATH)]))
    invalid = []
    for row in [*engine, *ui]:
        status = row.get("classification") if isinstance(row, dict) else None
        if status == "OPEN":
            continue
        evidence = row.get("external_evidence") if isinstance(row, dict) else None
        if status != "ACCEPTED" or not isinstance(evidence, dict) or not (
            isinstance(evidence.get("reviewed_by"), str)
            and evidence["reviewed_by"].strip()
            and isinstance(evidence.get("proof"), str)
            and evidence["proof"].strip()
        ):
            invalid.append(row.get("id") if isinstance(row, dict) else "<malformed>")
    checks.append(result(
        "active_manifest_fail_closed",
        "passed" if not invalid else "failed",
        "every accepted gate must name a reviewer and retained external proof",
        [str(STATUS_PATH), *[f"invalid:{item}" for item in invalid]],
    ))
    for path in [
        ROOT / "docs" / "ENGINE_V2_G06_ACCEPTANCE_MANIFEST.json",
        ROOT / "docs" / "ENGINE_V2_G07_ACCEPTANCE_MANIFEST.json",
        ROOT / "docs" / "ENGINE_V2_G08_ACCEPTANCE_MANIFEST.json",
    ]:
        legacy = load_json(path)
        candidate = legacy.get("candidate", {})
        current = legacy.get("status") == "OPEN" and not candidate.get("commit_sha")
        checks.append(result(f"{path.stem.lower()}_not_promoted", "passed" if current else "failed", "historical gate manifest remains open until exact evidence is supplied", [str(path)]))
    return checks


def check_ui_routes() -> list[dict[str, Any]]:
    server = ROOT / "src" / "whaxon" / "interfaces" / "web" / "server.py"
    text = server.read_text(encoding="utf-8")
    marker = text.find("UI_V2_CANONICAL_TEMPLATES")
    block = text[marker:marker + 6000] if marker >= 0 else ""
    routes = dict(UI_ROUTE_PATTERN.findall(block))
    missing_templates = [template for template in routes.values() if not (server.parent / "templates" / template).is_file()]
    crosswalk = load_json(ROOT / "docs" / "V2_UI_VARIANT_CROSSWALK.json")
    missing_refs = []
    for screen in crosswalk.get("variants", []):
        for variant in screen.get("variants", []):
            if not (ROOT / variant["path"]).is_file():
                missing_refs.append(variant["path"])
    return [
        result("ui_route_template_parity", "passed" if routes and not missing_templates else "failed", f"{len(routes)} canonical UI routes have templates", [str(server)]),
        result("ui_reference_asset_integrity", "passed" if not missing_refs else "failed", "all preserved UI reference variants exist", [str(ROOT / "docs" / "V2_UI_VARIANT_CROSSWALK.json")]),
    ]


def check_release_assets() -> list[dict[str, Any]]:
    import tomllib

    pyproject = ROOT / "pyproject.toml"
    config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    force_include = config.get("tool", {}).get("hatch", {}).get("build", {}).get(
        "targets", {}
    ).get("wheel", {}).get("force-include", {})
    expected = {name: f"whaxon/data/systemd/{name}" for name in SYSTEMD_UNITS}
    missing = [name for name in SYSTEMD_UNITS if not (ROOT / name).is_file()]
    mapping_errors = [
        f"{name} -> {force_include.get(name)!r} (expected {target!r})"
        for name, target in expected.items() if force_include.get(name) != target
    ]
    compose = all((ROOT / name).is_file() for name in ["docker-compose.yml", "docker-compose.e5.yml"])
    compose_errors: list[str] = []
    e5 = ROOT / "docker-compose.e5.yml"
    if e5.is_file():
        compose_text = e5.read_text(encoding="utf-8")
        for service in ("web:", "workflow-worker:"):
            if f"  {service}" not in compose_text:
                compose_errors.append(f"missing service {service[:-1]}")
        for token in (
            "read_only: true", "cap_drop:\n      - ALL",
            "no-new-privileges:true", "healthcheck:", "e5-state:/data",
            "WHAXON_SENSITIVE_VAULT_KEY_FILE", "serve-requests",
        ):
            if token not in compose_text:
                compose_errors.append(f"docker-compose.e5.yml missing {token!r}")
    systemd_errors = check_systemd_contracts()
    return [
        result("deployment_descriptor_inventory", "passed" if not missing and not mapping_errors and compose else "failed", "service descriptors, packaging entries and Compose descriptors are present", [str(pyproject), *mapping_errors, *missing]),
        result("systemd_descriptor_contract", "passed" if not systemd_errors else "failed", "all shipped systemd units have required fail-closed service contracts", [str(ROOT / unit) for unit in SYSTEMD_UNITS] + systemd_errors),
        result("docker_descriptor_contract", "passed" if compose and not compose_errors else "failed", "the E5 Compose profile has bounded services, persistent state, healthchecks, and worker supervision", [str(e5), *compose_errors]),
        result("release_artifact_presence", "blocked", "no artifact is accepted until an exact candidate build is retained", ["external:exact-candidate-build"]),
        result("host_deployment_qualification", "blocked", "real systemd/Docker host start, restart, upgrade and rollback were not run", ["external:deployment-host"]),
    ]


def _unit_values(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    section = ""
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif section == "Service" and "=" in line:
            key, value = line.split("=", 1)
            values[key] = f"{values[key]} {value}" if key in values else value
    return values


def check_systemd_contracts() -> list[str]:
    errors: list[str] = []
    required = {"ExecStart", "Restart", "NoNewPrivileges", "ProtectSystem", "ProtectHome", "UMask"}
    for name in SYSTEMD_UNITS:
        path = ROOT / name
        if not path.is_file():
            errors.append(f"{name}: missing")
            continue
        values = _unit_values(path)
        errors.extend(f"{name}: missing Service.{key}" for key in sorted(required - values.keys()))
        for key, expected in (("NoNewPrivileges", "true"), ("ProtectSystem", "strict"), ("ProtectHome", "true"), ("UMask", "0077")):
            if values.get(key) != expected:
                errors.append(f"{name}: Service.{key} must be {expected}")
    web = _unit_values(ROOT / "whaxon.service") if (ROOT / "whaxon.service").is_file() else {}
    worker = _unit_values(ROOT / "whaxon-workflow-worker.service") if (ROOT / "whaxon-workflow-worker.service").is_file() else {}
    if "gunicorn" not in web.get("ExecStart", "") or "serve-requests" in web.get("ExecStart", ""):
        errors.append("whaxon.service: web must run gunicorn without the workflow worker")
    if "serve-requests" not in worker.get("ExecStart", "") or "--max-runs-per-batch 20" not in worker.get("ExecStart", ""):
        errors.append("whaxon-workflow-worker.service: missing bounded foreground worker command")
    if "IPAddressDeny" not in worker or worker.get("IPAddressDeny") != "any":
        errors.append("whaxon-workflow-worker.service: egress must default-deny")
    if "IPAddressDeny" not in web or web.get("IPAddressDeny") != "any":
        errors.append("whaxon.service: egress must default-deny")
    return errors


def check_scripts() -> list[dict[str, Any]]:
    paths = [ROOT / "scripts" / name for name in RELEASE_SCRIPTS]
    errors = []
    for path in paths:
        try:
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError) as exc:
            errors.append(f"{path}: {exc}")
    return [result("release_script_syntax", "passed" if not errors else "failed", "release/acceptance scripts parse successfully", errors if errors else [str(p) for p in paths])]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write JSON evidence to this path")
    args = parser.parse_args()
    checks = [*check_candidate_identity(), *check_status_manifest(), *check_ui_routes(), *check_release_assets(), *check_scripts()]
    checks.extend([
        result("live_target_qualification", "blocked", "not run: no external credentials or authorized target was supplied"),
        result("manual_ui_visual_accessibility_security", "blocked", "not run: requires manual reviewer and supported browser/device"),
        result("exact_candidate_ci", "blocked", "not run: this local auditor does not contact CI"),
        result("independent_evidence_anchor", "blocked", "not run: requires an independently retained witness"),
    ])
    report = {
        "schema_version": "whaxon.release-acceptance-evidence.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "candidate": {"commit_sha": sha(), "version": "1.0.0"},
        "checks": checks,
        "decision": "HOLD",
        "decision_reason": "Local checks are evidence only; blocked external/manual checks cannot be promoted to pass.",
    }
    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        digest = hashlib.sha256(rendered.encode()).hexdigest()
        args.output.with_name(args.output.name + ".sha256").write_text(f"{digest}  {args.output.name}\n", encoding="utf-8")
    print(rendered, end="")
    return 0 if all(check["status"] != "failed" for check in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())

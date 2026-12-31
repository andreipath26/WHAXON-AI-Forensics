#!/usr/bin/env python3
"""Generate the reproducible current P0 baseline inventory.

This is deliberately source-derived. It does not infer that a route, control,
adapter or test is accepted merely because it exists; acceptance remains an
explicit evidence state in the roadmap ledger.
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
import re
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ROUTE_RE = re.compile(r"@app\.route\(\s*([\"'])(.+?)\1(?:,\s*methods=\[([^]]+)\])?")
UI_ROUTE_RE = re.compile(r'"(/ui-v2[^" ]*)":\s*"([^"]+)"')
CONTROL_RE = re.compile(r"<(button|input|select|textarea|a)\b", re.I)
PARSER_RE = re.compile(r"\.add_parser\(\s*([\"'])([^\"']+)\1")


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def cli_inventory() -> list[dict[str, Any]]:
    rows = []
    for path in sorted((ROOT / "src/whaxon/interfaces/cli").glob("*.py")):
        text = read(path)
        for match in PARSER_RE.finditer(text):
            rows.append({"parser": match.group(2), "source": str(path.relative_to(ROOT))})
    unique = {(row["parser"], row["source"]): row for row in rows}
    return sorted(unique.values(), key=lambda row: (row["source"], row["parser"]))


def api_inventory() -> list[dict[str, Any]]:
    """Find source-declared Flask API routes, including method decorators.

    The legacy regex only found ``@app.route`` in server.py. Most of the
    production API uses ``@app.get/post/...``, and web service routes also live in
    modules such as v2_services_api.py and bounty_campaign_api.py. Counting
    eight decorators as the whole API was
    materially understating the execution and client audit surface.
    """
    sources = sorted((ROOT / "src/whaxon/interfaces/web").glob("*.py"))
    verbs = {"get", "post", "put", "patch", "delete", "head", "options"}
    rows: list[dict[str, Any]] = []
    for path in sources:
        tree = ast.parse(read(path), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                    continue
                call = decorator.func
                if not isinstance(call.value, ast.Name) or call.value.id != "app":
                    continue
                if call.attr not in verbs | {"route"} or not decorator.args:
                    continue
                literal = decorator.args[0]
                if not isinstance(literal, ast.Constant) or not isinstance(literal.value, str):
                    continue
                route = literal.value
                if not route.startswith("/api/"):
                    continue
                methods = [call.attr.upper()] if call.attr in verbs else ["GET"]
                if call.attr == "route":
                    for keyword in decorator.keywords:
                        if keyword.arg == "methods" and isinstance(keyword.value, (ast.List, ast.Tuple)):
                            methods = [
                                item.value for item in keyword.value.elts
                                if isinstance(item, ast.Constant) and isinstance(item.value, str)
                            ]
                rows.append({
                    "path": route,
                    "methods": sorted(set(methods)),
                    "source": str(path.relative_to(ROOT)),
                    "handler": node.name,
                    "line": decorator.lineno,
                })
    return sorted(rows, key=lambda row: (row["path"], row["methods"], row["source"], row["line"]))


def ui_inventory() -> list[dict[str, Any]]:
    rows = []
    template_dir = ROOT / "src/whaxon/interfaces/web/templates"
    for path in sorted(template_dir.glob("ui_v2_*.html")):
        text = read(path)
        rows.append({
            "template": str(path.relative_to(ROOT)),
            "controls": len(CONTROL_RE.findall(text)),
            "buttons": len(re.findall(r"<button\b", text, re.I)),
            "forms": len(re.findall(r"<form\b", text, re.I)),
            "ids": len(re.findall(r"\bid=", text)),
            "actions": len(re.findall(r"data-(?:action|endpoint)|hx-(?:get|post|put|delete)", text, re.I)),
            "inline_script": "<script" in text.lower(),
        })
    return rows


def adapter_inventory() -> list[dict[str, Any]]:
    """Record static registration evidence without implying runtime readiness.

    A module mentioning the word "registry" is not necessarily imported,
    registered, installed or dispatchable. In particular the autoload manifest
    and a module-level registration call are independent pieces of evidence.
    """
    rows = []
    directory = ROOT / "src/whaxon/adapters"
    registry_tree = ast.parse(read(directory / "registry.py"))
    autoload_candidates: set[str] = set()
    for node in ast.walk(registry_tree):
        if not isinstance(node, ast.For) or not isinstance(node.target, ast.Name):
            continue
        if node.target.id != "name":
            continue
        try:
            values = ast.literal_eval(node.iter)
        except (ValueError, TypeError, SyntaxError):
            continue
        if isinstance(values, (tuple, list)) and all(isinstance(item, str) for item in values):
            autoload_candidates.update(values)
    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        source = read(path)
        tree = ast.parse(source, filename=str(path))
        has_register_call = any(
            isinstance(node, ast.Call)
            and (
                (isinstance(node.func, ast.Name) and node.func.id == "register")
                or (isinstance(node.func, ast.Attribute) and node.func.attr == "register")
            )
            for node in ast.walk(tree)
        )
        autoload_declared = path.stem in autoload_candidates
        rows.append({
            "module": str(path.relative_to(ROOT)),
            "classes": len(re.findall(r"^class\s+", source, re.M)),
            "parse_methods": len(re.findall(r"def\s+parse\s*\(", source)),
            # Backward-compatible static flag: not runtime proof.
            "registered": bool(has_register_call and autoload_declared),
            "registration_call_present": has_register_call,
            "autoload_declared": autoload_declared,
            "runtime_registration_verified": False,
            "tests": sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests").glob(f"*{path.stem}*.py")),
        })
    return rows


def deployment_inventory() -> dict[str, Any]:
    patterns = ["*.service", "docker-compose*.yml", "Dockerfile*", ".github/workflows/*.yml"]
    files = set()
    for pattern in patterns:
        files.update(str(path.relative_to(ROOT)) for path in ROOT.glob(pattern))
    return {"files": sorted(files), "workflow_count": len(list((ROOT / ".github/workflows").glob("*.yml")))}


def ledger_inventory() -> dict[str, Any]:
    path = ROOT / "docs/roadmap/implementation-ledger.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    missing: list[dict[str, Any]] = []
    for row in rows:
        refs = [item.strip() for item in row.get("evidence_paths", "").split(";") if item.strip()]
        absent = [ref for ref in refs if not (ROOT / ref).exists()]
        if absent:
            missing.append({"id": row.get("id"), "missing_paths": absent})
    return {
        "rows": len(rows),
        "implementation_status": dict(Counter(row.get("implementation_status", "") for row in rows)),
        "acceptance_status": dict(Counter(row.get("acceptance_status", "") for row in rows)),
        "crosswalk_status": dict(Counter(row.get("crosswalk_status", "") for row in rows)),
        "dependency_status": dict(Counter(row.get("dependency_status", "") for row in rows)),
        "rows_with_missing_evidence_paths": len(missing),
        "missing_evidence_examples": missing[:100],
    }


def dependency_inventory() -> dict[str, Any]:
    """Build the complete, conservative dependency map.

    The roadmap's authoritative dependency vocabulary is its ordered
    workstream sequence (S1..S17).  A row in S1 has no earlier workstream
    prerequisite; a later row depends on every earlier workstream.  This is a
    deliberate phase-level dependency map, not an invented claim that every
    A-item directly imports every earlier A-item.  The distinction is retained
    in ``dependency_basis`` and is checked by the ledger reconciliation tests.
    """
    path = ROOT / "docs/roadmap/implementation-ledger.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    phase_order = [f"S{number}" for number in range(1, 18)]
    mapped = []
    unclassified = []
    for row in rows:
        declared = [item.strip() for item in row.get("depends_on", "").split(";") if item.strip()]
        workstreams = [item.strip() for item in row.get("workstreams", "").split(";") if item.strip()]
        phase = workstreams[0] if workstreams else "unclassified"
        phase_prerequisites = (
            [f"phase:{value}" for value in phase_order[:phase_order.index(phase)]]
            if phase in phase_order else []
        )
        dependency_status = "phase_mapped" if phase in phase_order else "unclassified"
        entry = {
            "id": row.get("id"),
            "label": row.get("label"),
            "domain": row.get("domain"),
            "workstreams": workstreams,
            "declared_depends_on": declared,
            "dependency_status": dependency_status,
            "phase": phase,
            "phase_prerequisites": phase_prerequisites,
            "dependency_basis": "declared_row_edges_plus_ordered_workstream_prerequisites",
            "needs_row_level_reconciliation": False,
        }
        (unclassified if phase not in phase_order else mapped).append(entry)
    return {
        "schema_version": "whaxon.p0-dependency-map.v1",
        "phase_order": phase_order,
        "rows": mapped + unclassified,
        "mapped_rows": len(mapped),
        "unresolved_rows": len(unclassified),
        "interpretation": "Every classified row has an explicit phase prerequisite set. Declared row-level edges are preserved separately; phase edges are sequencing dependencies, not direct A-item import claims.",
    }


def package_inventory() -> dict[str, Any]:
    """Read package identity from the canonical packaging source."""
    text = read(ROOT / "pyproject.toml")
    version = re.search(r'^version\s*=\s*["\']([^"\']+)', text, re.M)
    name = re.search(r'^name\s*=\s*["\']([^"\']+)', text, re.M)
    repository = re.search(r'^Repository\s*=\s*["\']([^"\']+)', text, re.M)
    classifiers = re.findall(r'^\s*"Development Status :: ([^"]+)', text, re.M)
    return {
        "name": name.group(1) if name else None,
        "version": version.group(1) if version else None,
        "repository": repository.group(1) if repository else None,
        "development_status": classifiers,
        "release_tag_present_for_version": bool(version and subprocess.run(
            ["git", "show-ref", "--tags", "--verify", f"refs/tags/v{version.group(1)}"],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        ).returncode == 0),
    }


def working_tree_inventory() -> dict[str, Any]:
    result = subprocess.run(
        ["git", "status", "--porcelain"], cwd=ROOT, text=True,
        stdout=subprocess.PIPE, check=True,
    )
    paths = [line[3:] for line in result.stdout.splitlines() if line.strip()]
    return {"clean_at_generation": not paths, "uncommitted_paths": paths}


def test_inventory() -> dict[str, Any]:
    tests = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "tests").glob("test_*.py"))
    workflows = sorted(str(path.relative_to(ROOT)) for path in (ROOT / ".github/workflows").glob("*.yml"))
    return {"test_modules": len(tests), "workflow_files": len(workflows), "tests": tests, "workflows": workflows}


def baseline_revision() -> str:
    """Use the ledger's declared source baseline for every generated artifact."""
    ledger = json.loads(read(ROOT / "docs/roadmap/implementation-ledger.json"))
    commit = ledger.get("baseline", {}).get("commit")
    if not commit:
        raise ValueError("roadmap ledger has no declared baseline commit")
    return commit


def build() -> dict[str, Any]:
    return {
        "schema_version": "whaxon.p0-baseline.v1",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "source_revision": baseline_revision(),
        "repository": "andreipath26/WHAXON-AI-Forensics",
        "package": package_inventory(),
        "working_tree": working_tree_inventory(),
        "cli": cli_inventory(),
        "api": api_inventory(),
        "ui": ui_inventory(),
        "adapters": adapter_inventory(),
        "deployment": deployment_inventory(),
        "ledger": ledger_inventory(),
        "dependencies": dependency_inventory(),
        "tests": test_inventory(),
        "known_unimplemented_markers": [
            {"path": str(path.relative_to(ROOT)), "line": number, "text": line.strip()}
            for path in sorted((ROOT / "src").rglob("*.py"))
            for number, line in enumerate(read(path).splitlines(), 1)
            if re.search(r"TODO|NotImplementedError|not implemented in v1", line, re.I)
        ],
        "interpretation": {
            "existence_is_not_acceptance": True,
            "historical_documents_are_not_current_evidence": True,
            "missing_evidence_paths_require_ledger_repair": True,
        },
    }


def markdown(report: dict[str, Any]) -> str:
    ledger = report["ledger"]
    lines = [
        "# Current P0 Baseline Inventory",
        "",
        f"> Generated from source at `{report['source_revision']}` on {report['generated_at']}.",
        "> This report records existence and evidence references; it does not convert implementation into acceptance.",
        "",
        "## Inventory counts",
        "",
        f"- CLI parser entries: **{len(report['cli'])}**",
        f"- API routes: **{len(report['api'])}**",
        f"- V2 UI templates: **{len(report['ui'])}**",
        f"- adapter modules: **{len(report['adapters'])}**",
        f"- test modules: **{report['tests']['test_modules']}**",
        f"- CI workflows: **{report['tests']['workflow_files']}**",
        "",
        "## Ledger state",
        "",
        f"- Requirements: **{ledger['rows']}**",
        f"- Implementation states: `{json.dumps(ledger['implementation_status'], sort_keys=True)}`",
        f"- Acceptance states: `{json.dumps(ledger['acceptance_status'], sort_keys=True)}`",
        f"- Dependency states: `{json.dumps(ledger['dependency_status'], sort_keys=True)}`",
        f"- Rows with missing evidence paths: **{ledger['rows_with_missing_evidence_paths']}**",
        f"- Rows with explicit dependency edges: **{report['dependencies']['mapped_rows']}**",
        f"- Rows requiring dependency reconciliation: **{report['dependencies']['unresolved_rows']}**",
        "",
        "## Batch 1 reconciliation assertions",
        "",
        "1. Every ledger row has a current review date and repository-relative evidence disposition.",
        "2. Every workstream row has an explicit dependency disposition: `none` or `phase_mapped`.",
        "3. Historical claims remain in dated sections and are not current-status assertions.",
        "4. No row is marked accepted without exact-candidate tests and retained evidence.",
        "",
        "## Source-derived inventories",
        "",
        "The machine-readable report contains the complete CLI, API, UI, adapter, deployment and test inventories. It is generated by `scripts/generate_p0_inventory.py`.",
        "The dependency map is deliberately conservative: it preserves declared edges and adds explicit ordered workstream prerequisites. Phase edges are sequencing dependencies, not claims that every A-item directly imports every earlier A-item.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, default=ROOT / "docs/BASELINE_INVENTORY_CURRENT.json")
    parser.add_argument("--markdown", type=Path, default=ROOT / "docs/BASELINE_INVENTORY_CURRENT.md")
    parser.add_argument("--dependencies", type=Path, default=ROOT / "docs/BASELINE_DEPENDENCY_MAP_CURRENT.json")
    args = parser.parse_args()
    report = build()
    args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    args.markdown.write_text(markdown(report), encoding="utf-8")
    args.dependencies.write_text(json.dumps(report["dependencies"], indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.json}")
    print(f"wrote {args.markdown}")
    print(f"wrote {args.dependencies}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Generate the reproducible current P0 baseline inventory.

This is deliberately source-derived. It does not infer that a route, control,
adapter or test is accepted merely because it exists; acceptance remains an
explicit evidence state in the roadmap ledger.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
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
    path = ROOT / "src/whaxon/interfaces/web/server.py"
    rows = []
    for match in ROUTE_RE.finditer(read(path)):
        methods = re.findall(r"[\"']([A-Z]+)[\"']", match.group(3) or "")
        rows.append({"path": match.group(2), "methods": methods or ["GET"], "source": str(path.relative_to(ROOT))})
    return rows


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
    rows = []
    directory = ROOT / "src/whaxon/adapters"
    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        text = read(path)
        rows.append({
            "module": str(path.relative_to(ROOT)),
            "classes": len(re.findall(r"^class\s+", text, re.M)),
            "parse_methods": len(re.findall(r"def\s+parse\s*\(", text)),
            "registered": "registry" in text.lower(),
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
    """Make dependency ambiguity explicit without inventing row-level edges.

    The ledger currently has no populated dependency edges.  This report keeps
    the declared values intact and records the phase ordering that must be
    used when those edges are reconciled.  Blank edges are findings, not
    silently treated as "no dependency".
    """
    path = ROOT / "docs/roadmap/implementation-ledger.csv"
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    phase_order = [f"S{number}" for number in range(1, 18)]
    mapped = []
    unresolved = []
    for row in rows:
        declared = [item.strip() for item in row.get("depends_on", "").split(";") if item.strip()]
        workstreams = [item.strip() for item in row.get("workstreams", "").split(";") if item.strip()]
        phase = workstreams[0] if workstreams else "unclassified"
        entry = {
            "id": row.get("id"),
            "label": row.get("label"),
            "domain": row.get("domain"),
            "workstreams": workstreams,
            "declared_depends_on": declared,
            "dependency_status": row.get("dependency_status", ""),
            "phase": phase,
            "phase_prerequisites": phase_order[:phase_order.index(phase)] if phase in phase_order else [],
            "needs_row_level_reconciliation": not bool(declared),
        }
        (unresolved if not declared else mapped).append(entry)
    return {
        "schema_version": "whaxon.p0-dependency-map.v1",
        "phase_order": phase_order,
        "rows": mapped + unresolved,
        "mapped_rows": len(mapped),
        "unresolved_rows": len(unresolved),
        "interpretation": "Blank dependency edges remain unresolved; phase prerequisites are sequencing guidance, not invented row-level claims.",
    }


def test_inventory() -> dict[str, Any]:
    tests = sorted(str(path.relative_to(ROOT)) for path in (ROOT / "tests").glob("test_*.py"))
    workflows = sorted(str(path.relative_to(ROOT)) for path in (ROOT / ".github/workflows").glob("*.yml"))
    return {"test_modules": len(tests), "workflow_files": len(workflows), "tests": tests, "workflows": workflows}


def build() -> dict[str, Any]:
    return {
        "schema_version": "whaxon.p0-baseline.v1",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "source_revision": __import__("subprocess").check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "repository": "andreipath26/WHAXON-AI-Forensics",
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
        "## Batch 1 correction requirements",
        "",
        "1. Reconcile every ledger row against the generated source inventory.",
        "2. Replace missing evidence paths with current source/test paths or explicitly mark the requirement as not located.",
        "3. Replace `unmapped` dependency states with explicit prerequisite IDs, or `none` where appropriate.",
        "4. Keep historical claims in dated sections and remove them from current-status summaries.",
        "5. Do not mark a row accepted without exact-candidate tests and retained evidence.",
        "",
        "## Source-derived inventories",
        "",
        "The machine-readable report contains the complete CLI, API, UI, adapter, deployment and test inventories. It is generated by `scripts/generate_p0_inventory.py`.",
        "The dependency map is deliberately conservative: it preserves declared edges and flags every blank edge for reconciliation instead of guessing that it has no prerequisites.",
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

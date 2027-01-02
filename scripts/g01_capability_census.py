#!/usr/bin/env python3
"""Deterministic G01 surface/capability census, without executing any target tools.

This is inventory evidence, not provider qualification or dispatch permission.
Use alongside the live registry and the controlled G01 lab qualification.
"""
from __future__ import annotations

import ast
import csv
import json
from pathlib import Path
from typing import Any

from generate_p0_inventory import (
    adapter_inventory,
    api_inventory,
    cli_inventory,
    deployment_inventory,
    ui_inventory,
)

ROOT = Path(__file__).resolve().parents[1]
ADAPTER_ROOT = ROOT / "src/whaxon/adapters"
CATALOG = ROOT / "src/whaxon/data/tools.json"
CLI_CROSSWALK = ROOT / "docs/ENGINE_V2_G01_CLI_MODE_INVENTORY.csv"
PROVIDER_CONTRACT = ROOT / "src/whaxon/core/provider_execution.py"


def _literal_assignment(tree: ast.Module, name: str) -> Any:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            value = node.value
            if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "frozenset":
                if len(value.args) != 1 or value.keywords:
                    raise ValueError(f"{name}: unsupported frozenset declaration")
                value = value.args[0]
            return ast.literal_eval(value)
    raise ValueError(f"missing provider contract: {name}")


def build() -> dict[str, Any]:
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))["tools"]
    adapters = adapter_inventory()
    adapters_by_module = {
        Path(row["module"]).stem: row for row in adapters
    }
    contract_ast = ast.parse(PROVIDER_CONTRACT.read_text(encoding="utf-8"))
    semantic = _literal_assignment(contract_ast, "SEMANTIC_OPERATION_TO_TOOL")
    first_party = _literal_assignment(contract_ast, "FIRST_PARTY_PROVIDER_CAPABILITY_IDS")
    registered_tools: set[str] = set()
    for module_name, row in adapters_by_module.items():
        if not row["registered"]:
            continue
        tree = ast.parse((ADAPTER_ROOT / f"{module_name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "tool_id" for t in node.targets
            ) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                registered_tools.add(node.value.value)
    issues = []
    ids = [row["id"] for row in catalog]
    if len(ids) != len(set(ids)):
        issues.append("duplicate catalog tool IDs")
    tool_ids = set(ids)
    for operation, tool_id in semantic.items():
        if tool_id not in tool_ids:
            issues.append(f"{operation}: semantic tool missing from catalog: {tool_id}")
        if tool_id not in registered_tools:
            issues.append(f"{operation}: semantic tool adapter is not autoload-registered: {tool_id}")
    for tool in catalog:
        if tool.get("transport", "cli") == "cli" and tool["id"] not in registered_tools:
            issues.append(f"{tool['id']}: CLI catalog tool lacks autoload-registered adapter")
        if not tool.get("v2_capability_ids"):
            issues.append(f"{tool['id']}: missing V2 capability IDs")
    with CLI_CROSSWALK.open(encoding="utf-8", newline="") as stream:
        cli_modes = list(csv.DictReader(stream))
    if len(cli_modes) != len({row["mode"] for row in cli_modes}):
        issues.append("duplicate CLI crosswalk modes")
    api = api_inventory()
    cli_parsers = cli_inventory()
    if not any(row["source"].endswith("bounty_campaign_api.py") for row in api):
        issues.append("bounty campaign API omitted from route inventory")
    if not any(row["source"].endswith("v2_services_api.py") for row in api):
        issues.append("V2 service API omitted from route inventory")
    ui = ui_inventory()
    deployments = deployment_inventory()
    roadmap_path = ROOT / "docs/roadmap/implementation-ledger.csv"
    with roadmap_path.open(encoding="utf-8", newline="") as stream:
        roadmap = list(csv.DictReader(stream))
    if len(roadmap) != len({row.get("id") for row in roadmap}):
        issues.append("duplicate roadmap requirement IDs")
    if any(not row.get("implementation_status") or not row.get("acceptance_status") for row in roadmap):
        issues.append("roadmap requirement lacks implementation/acceptance disposition")
    if len(ui) != len({row["template"] for row in ui}):
        issues.append("duplicate V2 UI template inventory records")
    if not deployments["files"] or not deployments["workflow_count"]:
        issues.append("deployment and CI source inventory unavailable")
    surfaces = {
        "roadmap_requirement_rows": len(roadmap),
        "ui_v2_controls_static": sum(row["controls"] for row in ui),
        "deployment_assets": len(deployments["files"]),
        "ci_workflows": deployments["workflow_count"],
        "catalog_tools": len(catalog),
        "semantic_operations": len(semantic),
        "first_party_capability_ids": len(first_party),
        "autoload_adapter_modules": sum(bool(row["autoload_declared"]) for row in adapters),
        "registered_adapter_tool_ids_static": len(registered_tools),
        "cli_mode_crosswalk_rows": len(cli_modes),
        "cli_parser_entries": len(cli_parsers),
        "api_route_entries": len(api),
        "ui_v2_templates": len(ui),
    }
    return {
        "schema_version": "whaxon.g01-capability-census.v1",
        "source": "repository-static",
        "qualification": "unverified",
        "execution_authorization_granted": False,
        "surfaces": surfaces,
        "catalog": [
            {
                "tool_id": tool["id"],
                "transport": tool.get("transport", "cli"),
                "capability_ids": tool.get("v2_capability_ids", []),
                "adapter_registered_static": tool["id"] in registered_tools,
                "installed": None,
                "lab_qualified": None,
            }
            for tool in sorted(catalog, key=lambda item: item["id"])
        ],
        "semantic_bindings": [
            {"operation": operation, "tool_id": tool_id}
            for operation, tool_id in sorted(semantic.items())
        ],
        "first_party_capability_ids": sorted(first_party),
        "deployment_files": deployments["files"],
        "api_routes": api,
        "ui_v2_templates": ui,
        "cli_mode_inventory": cli_modes,
        "cli_parser_inventory": cli_parsers,
        "adapter_modules": adapters,
        "roadmap": [
            {"requirement_id": row["id"], "implementation": row["implementation_status"],
             "acceptance": row["acceptance_status"]}
            for row in roadmap
        ],
        "issues": sorted(issues),
    }


def main() -> int:
    result = build()
    print(json.dumps(result, indent=2, sort_keys=True))
    return 1 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

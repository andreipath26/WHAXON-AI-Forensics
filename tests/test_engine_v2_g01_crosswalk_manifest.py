"""Keep the authoritative machine-readable G01 crosswalk truthful."""
from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "docs" / "ENGINE_V2_G01_CROSSWALK.json"
CSV_PATH = ROOT / "docs" / "ENGINE_V2_G01_CROSSWALK.csv"


_INVENTORY_SPEC = importlib.util.spec_from_file_location(
    "g01_inventory", ROOT / "tests" / "test_engine_v2_legacy_callsite_inventory.py",
)
assert _INVENTORY_SPEC and _INVENTORY_SPEC.loader
_INVENTORY = importlib.util.module_from_spec(_INVENTORY_SPEC)
_INVENTORY_SPEC.loader.exec_module(_INVENTORY)


def test_g01_crosswalk_manifest_has_all_guarded_surface_rows() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "whaxon.engine-v2.g01-crosswalk.v1"
    assert manifest["status"] == "closed"
    assert manifest["authority"] == "docs/ENGINE_V2_LEGACY_EXECUTION_INVENTORY.md"

    with (ROOT / "docs" / "ENGINE_V2_G01_CLI_MODE_INVENTORY.csv").open(
        newline="", encoding="utf-8",
    ) as handle:
        cli_mode_count = sum(1 for _ in csv.DictReader(handle))
    generator_spec = importlib.util.spec_from_file_location(
        "g01_source_inventory", ROOT / "scripts" / "generate_p0_inventory.py",
    )
    assert generator_spec and generator_spec.loader
    generator = importlib.util.module_from_spec(generator_spec)
    generator_spec.loader.exec_module(generator)
    expected_counts = {
        "cli_modes": cli_mode_count,
        "api_routes": len(_INVENTORY.EXPECTED_API_ROUTE_HANDLERS),
        "ui_routes": len(_INVENTORY.EXPECTED_UI_ROUTE_HANDLERS),
        "catalog_transports": len(_INVENTORY.EXPECTED_CATALOG_TRANSPORTS),
        "semantic_operations": len(_INVENTORY.EXPECTED_V2_SEMANTIC_OPERATIONS),
        "runner_calls": sum(_INVENTORY.EXPECTED_RUNNER_CALLS.values()),
        "service_calls": sum(_INVENTORY.EXPECTED_SERVICE_CALLS.values()),
        "external_sinks": sum(_INVENTORY.EXPECTED_EXTERNAL_SINKS.values()),
        "all_api_routes": len(generator.api_inventory()),
        "ui_v2_templates": len(generator.ui_inventory()),
        "catalog_tools_complete": len(json.loads(
            (ROOT / "src/whaxon/data/tools.json").read_text(encoding="utf-8"),
        )["tools"]),
    }
    surfaces = manifest["surfaces"]
    assert set(surfaces) == set(expected_counts)
    for surface, count in expected_counts.items():
        row = surfaces[surface]
        assert row["count"] == count
        assert (ROOT / row["inventory"]).is_file()
        assert (ROOT / row["guard"]).is_file()
    for guard in manifest["required_guards"]:
        assert (ROOT / guard).is_file()


def test_g01_crosswalk_csv_is_a_complete_projection_of_json() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(manifest["surfaces"])
    assert {row["surface"] for row in rows} == set(manifest["surfaces"])
    for row in rows:
        source = manifest["surfaces"][row["surface"]]
        assert row["inventory"] == source["inventory"]
        assert row["guard"] == source["guard"]
        assert int(row["count"]) == source["count"]
        assert row["status"] == manifest["status"]

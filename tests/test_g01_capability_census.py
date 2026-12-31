"""G01 repository census must cover every public API and catalog mapping."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_g01_static_census_fails_on_unmapped_catalog_or_surface():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/g01_capability_census.py")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    report = json.loads(completed.stdout)
    assert report["issues"] == []
    assert report["execution_authorization_granted"] is False
    assert report["qualification"] == "unverified"
    assert report["surfaces"]["api_route_entries"] > 200
    assert report["surfaces"]["ui_v2_templates"] == 22
    assert report["surfaces"]["catalog_tools"] >= 29
    assert report["surfaces"]["roadmap_requirement_rows"] == 282
    assert report["surfaces"]["ui_v2_controls_static"] > 500
    assert report["surfaces"]["deployment_assets"] > 5
    assert report["surfaces"]["ci_workflows"] > 0
    assert len(report["roadmap"]) == 282
    assert all(row["requirement_id"] and row["implementation"] and row["acceptance"]
               for row in report["roadmap"])
    assert report["surfaces"]["semantic_operations"] >= 19
    assert len(report["catalog"]) == report["surfaces"]["catalog_tools"]
    assert len(report["api_routes"]) == report["surfaces"]["api_route_entries"]
    assert len(report["ui_v2_templates"]) == report["surfaces"]["ui_v2_templates"]
    assert len(report["cli_mode_inventory"]) == report["surfaces"]["cli_mode_crosswalk_rows"]
    assert len(report["cli_parser_inventory"]) == report["surfaces"]["cli_parser_entries"]
    assert all(row["path"].startswith("/api/") and row["handler"] and row["source"]
               for row in report["api_routes"])
    assert all(row["template"] and isinstance(row["controls"], int)
               for row in report["ui_v2_templates"])
    assert all(row["capability_ids"] for row in report["catalog"])
    assert all(row["lab_qualified"] is None for row in report["catalog"])


def test_g01_census_source_covers_native_first_party_provider_manifest():
    completed = subprocess.run(
        [sys.executable, str(ROOT / "scripts/g01_capability_census.py")],
        cwd=ROOT, capture_output=True, text=True, check=True,
    )
    report = json.loads(completed.stdout)
    assert "recon.http" in report["first_party_capability_ids"]
    assert "session.ssh.command" in report["first_party_capability_ids"]
    assert "session.wmi.command" in report["first_party_capability_ids"]
    assert any(row["operation"] == "network.services.discover" and row["tool_id"] == "nmap"
               for row in report["semantic_bindings"])

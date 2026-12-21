"""Keep the bounded G04 report/evidence map source-backed and explicitly open."""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "docs" / "ENGINE_V2_G04_REPORT_EVIDENCE_MANIFEST.json"
CSV_PATH = ROOT / "docs" / "ENGINE_V2_G04_REPORT_EVIDENCE_MANIFEST.csv"


def test_g04_manifest_is_open_and_source_bound() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "whaxon.engine-v2.g04-report-evidence-manifest.v1"
    assert manifest["status"] == "open"
    assert manifest["evidence_status"] == "bounded_internal"
    assert manifest["limitations"]
    assert {area["id"] for area in manifest["areas"]} == {
        "report_generation_status",
        "evidence_attachment_lifecycle",
        "coverage_gap_disclosure",
        "snapshot_backup_preservation",
        "custody_and_audit_anchor",
    }
    for area in manifest["areas"]:
        assert area["sources"] and area["tests"] and area["remaining"]
        for relative in [*area["sources"], *area["tests"]]:
            assert (ROOT / relative).is_file(), relative


def test_g04_csv_is_a_projection_of_json() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["area_id"] for row in rows] == [area["id"] for area in manifest["areas"]]
    for row, area in zip(rows, manifest["areas"], strict=True):
        assert row["label"] == area["label"]
        assert row["status"] == manifest["status"]
        assert row["evidence_status"] == manifest["evidence_status"]
        assert row["sources"].split(";") == area["sources"]
        assert row["tests"].split(";") == area["tests"]
        assert row["remaining"] == area["remaining"]

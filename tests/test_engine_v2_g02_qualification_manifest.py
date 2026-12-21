"""Keep the bounded G02 qualification map source-backed and explicitly open."""
from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "docs" / "ENGINE_V2_G02_QUALIFICATION_MANIFEST.json"
CSV_PATH = ROOT / "docs" / "ENGINE_V2_G02_QUALIFICATION_MANIFEST.csv"


def test_g02_manifest_is_open_and_has_source_backed_areas() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "whaxon.engine-v2.g02-qualification-manifest.v1"
    assert manifest["status"] == "open"
    assert manifest["evidence_status"] == "bounded_internal"
    assert manifest["limitations"]
    assert {area["id"] for area in manifest["areas"]} == {
        "authorization_entrypoints",
        "target_identity_redirects",
        "network_isolation",
        "lifecycle_races",
        "ai_policy_boundary",
    }
    for area in manifest["areas"]:
        assert area["sources"] and area["tests"] and area["remaining"]
        for path in [*area["sources"], *area["tests"]]:
            assert (ROOT / path).is_file(), path


def test_g02_csv_is_a_projection_of_json() -> None:
    manifest = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    by_id = {area["id"]: area for area in manifest["areas"]}
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(by_id)
    for row in rows:
        area = by_id[row["area"]]
        assert row["label"] == area["label"]
        assert row["status"] == manifest["status"]
        assert row["evidence_status"] == manifest["evidence_status"]
        assert row["remaining"] == area["remaining"]

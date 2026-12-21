from __future__ import annotations

import csv
import json
from pathlib import Path

ROOT = Path(__file__).parents[1]
MANIFEST = ROOT / "docs/ENGINE_V2_G03_VALIDATION_MANIFEST.json"
CROSSWALK = ROOT / "docs/ENGINE_V2_G03_VALIDATION_MANIFEST.csv"


def test_g03_manifest_is_open_and_source_bound():
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "whaxon.engine-v2.g03-validation-manifest.v1"
    assert payload["status"] == "open"
    assert payload["evidence_status"] == "bounded_internal"
    assert payload["areas"]
    ids = {area["id"] for area in payload["areas"]}
    assert ids == {"validator_methods", "conservative_outcomes", "retest_eligibility", "ai_ui_promotion_boundary", "verification_provenance"}
    for area in payload["areas"]:
        assert area["sources"] and area["tests"] and area["remaining"]
        for relative in (*area["sources"], *area["tests"]):
            assert (ROOT / relative).is_file(), relative


def test_g03_csv_is_a_complete_projection():
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    with CROSSWALK.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["area_id"] for row in rows] == [area["id"] for area in payload["areas"]]
    for row, area in zip(rows, payload["areas"], strict=True):
        assert row["status"] == payload["status"]
        assert row["evidence_status"] == payload["evidence_status"]
        assert row["label"] == area["label"]

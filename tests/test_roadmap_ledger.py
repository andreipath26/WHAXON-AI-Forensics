"""Regression tests for the roadmap ledger's canonical JSON/CSV contract."""
from __future__ import annotations

import copy
import csv
import io
import json

import pytest

from scripts import roadmap_ledger


@pytest.fixture
def ledger():
    source = roadmap_ledger.ROOT / roadmap_ledger.RELATIVE_LEDGER
    return json.loads(source.read_text(encoding="utf-8"))


def test_checked_in_projection_and_counts_match(ledger):
    roadmap_ledger.synchronize()
    rows = list(csv.DictReader(io.StringIO(roadmap_ledger.render_csv(ledger))))
    assert len(rows) == 282
    assert [row["id"] for row in rows] == [item["id"] for item in ledger["items"]]
    for row, item in zip(rows, ledger["items"], strict=True):
        assert row["implementation_status"] == item["implementation_status"]
        assert row["acceptance_status"] == item["acceptance_status"]
        assert json.loads(row["acceptance_criteria"]) == item["acceptance_criteria"]


def test_reject_duplicate_and_stale_counts(ledger):
    duplicate = copy.deepcopy(ledger)
    duplicate["items"][0]["id"] = duplicate["items"][1]["id"]
    with pytest.raises(ValueError, match="exactly once"):
        roadmap_ledger.validate(duplicate, roadmap_ledger.ROOT)
    ledger["counts"]["items"] -= 1
    with pytest.raises(ValueError, match="counts"):
        roadmap_ledger.validate(ledger, roadmap_ledger.ROOT)


def test_refuse_missing_current_and_unsafe_evidence(ledger):
    path = ledger["items"][0]["evidence"][0]
    path["path"] = "missing-source-file.py"
    with pytest.raises(ValueError, match="current evidence missing"):
        roadmap_ledger.validate(ledger, roadmap_ledger.ROOT)
    path["path"] = "../outside.py"
    with pytest.raises(ValueError, match="non-repository"):
        roadmap_ledger.validate(ledger, roadmap_ledger.ROOT)


def test_historical_references_are_not_current_proof(ledger):
    rows = list(csv.DictReader(io.StringIO(roadmap_ledger.render_csv(ledger))))
    assert any(row["historical_references"] for row in rows)
    for row in rows:
        current = set(filter(None, row["evidence_paths"].split(";")))
        historical = set(filter(None, row["historical_references"].split(";")))
        assert current.isdisjoint(historical)


def test_acceptance_cannot_be_asserted_without_explicit_evidence(ledger):
    ledger["items"][0]["acceptance_status"] = "accepted"
    ledger["counts"] = roadmap_ledger.counts(ledger["items"])
    with pytest.raises(ValueError, match="explicit acceptance evidence"):
        roadmap_ledger.validate(ledger, roadmap_ledger.ROOT)


def test_csv_drift_fails_and_regenerates(tmp_path, ledger):
    # All current evidence paths must still resolve to the fixture root.
    for item in ledger["items"]:
        for evidence in item["evidence"]:
            if evidence["kind"] in roadmap_ledger.CURRENT_KINDS:
                path = tmp_path / evidence["path"]
                if not path.exists():
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
    source = tmp_path / roadmap_ledger.RELATIVE_LEDGER
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(json.dumps(ledger), encoding="utf-8")
    roadmap_ledger.synchronize(tmp_path, write=True)
    roadmap_ledger.synchronize(tmp_path)
    source.with_suffix(".csv").write_text("stale", encoding="utf-8")
    with pytest.raises(ValueError, match="CSV drift"):
        roadmap_ledger.synchronize(tmp_path)
    roadmap_ledger.synchronize(tmp_path, write=True)
    roadmap_ledger.synchronize(tmp_path)

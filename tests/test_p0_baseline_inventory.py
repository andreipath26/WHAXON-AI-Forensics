"""Regression checks for the source-derived Batch 1 baseline inventory."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_generator():
    path = ROOT / "scripts/generate_p0_inventory.py"
    spec = importlib.util.spec_from_file_location("p0_inventory", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_inventory_is_source_derived_and_complete_for_batch_one():
    report = load_generator().build()

    assert report["repository"] == "andreipath26/WHAXON-AI-Forensics"
    assert len(report["cli"]) > 0
    assert len(report["api"]) > 0
    assert len(report["ui"]) == 22
    assert len(report["adapters"]) > 0
    assert report["ledger"]["rows"] == 282
    assert report["ledger"]["rows_with_missing_evidence_paths"] == 0
    assert report["dependencies"]["mapped_rows"] == 282
    assert report["dependencies"]["unresolved_rows"] == 0
    assert report["package"]["version"] == "1.0.0"
    assert report["package"]["repository"] == "https://github.com/andreipath26/WHAXON-AI-Forensics"
    assert isinstance(report["working_tree"]["clean_at_generation"], bool)
    ledger = json.loads((ROOT / "docs/roadmap/implementation-ledger.json").read_text())
    assert report["source_revision"] == ledger["baseline"]["commit"]


def test_inventory_does_not_confuse_existence_with_acceptance():
    report = load_generator().build()

    assert report["interpretation"]["existence_is_not_acceptance"] is True
    assert report["interpretation"]["historical_documents_are_not_current_evidence"] is True
    assert report["interpretation"]["missing_evidence_paths_require_ledger_repair"] is True

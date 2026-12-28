"""Regression tests for exact-candidate production qualification fail-closed behavior."""
from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import pytest

from scripts.validate_production_qualification import validate


def _fixture(tmp_path: Path) -> Namespace:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        "[project]\nname='whaxon'\nversion='1.0.0'\n", encoding="utf-8"
    )
    manifest = repo / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "categories": [
                    {"id": "coverage", "checks": [{"id": "coverage_matrix"}]}
                ]
            }
        ),
        encoding="utf-8",
    )
    return Namespace(
        repo_root=repo,
        manifest=manifest,
        evidence_dir=tmp_path / "missing-evidence",
        artifact_dir=tmp_path / "empty-dist",
        artifact_manifest=None,
        candidate_sha="a" * 40,
        version="1.0.0",
        output=tmp_path / "report.json",
        allow_missing=False,
    )


def test_missing_evidence_blocks_exact_candidate(tmp_path: Path) -> None:
    report, exit_code = validate(_fixture(tmp_path))
    assert report["decision"] == "HOLD"
    assert report["summary"]["blocked"] >= 1
    assert exit_code == 1


def test_inventory_mode_is_explicitly_non_qualifying(tmp_path: Path) -> None:
    args = _fixture(tmp_path)
    args.allow_missing = True
    report, exit_code = validate(args)
    assert report["decision"] == "HOLD"
    assert exit_code == 0


def test_abbreviated_candidate_sha_is_rejected(tmp_path: Path) -> None:
    args = _fixture(tmp_path)
    args.candidate_sha = "a" * 12
    with pytest.raises(ValueError, match="full 40-digit"):
        validate(args)

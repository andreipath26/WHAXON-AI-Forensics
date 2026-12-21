"""Static G01 guard for the advertised CLI/deployment surface crosswalk."""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _repo_path(value: str) -> Path:
    return ROOT / value


def test_cli_inventory_sources_and_regressions_exist() -> None:
    inventory = ROOT / "docs" / "ENGINE_V2_G01_CLI_MODE_INVENTORY.csv"
    rows = list(csv.DictReader(inventory.open(encoding="utf-8", newline="")))
    assert rows, "G01 CLI inventory must not be empty"
    modes = [row["mode"] for row in rows]
    assert len(modes) == len(set(modes)), "G01 CLI modes must be unique"

    missing: list[str] = []
    for row in rows:
        source = row["dispatcher_source"].strip()
        if not _repo_path(source).is_file():
            missing.append(f"{row['mode']}: source {source}")
        for guard in row["regression_guard"].split(";"):
            test_path = guard.strip().split("::", 1)[0]
            if test_path and not (ROOT / "tests" / test_path).is_file():
                missing.append(f"{row['mode']}: regression {test_path}")
    assert not missing, "G01 CLI inventory references missing files: " + ", ".join(missing)


def test_g01_deployment_crosswalk_names_real_assets_and_guards() -> None:
    crosswalk = ROOT / "docs" / "ENGINE_V2_G01_SURFACE_CROSSWALK.md"
    text = crosswalk.read_text(encoding="utf-8")
    required_assets = (
        ".github/workflows/ci.yml",
        "Dockerfile",
        "docker-compose.g01-lab.yml",
        "docker-compose.e5.yml",
        "whaxon-workflow-worker.service",
        "src/whaxon/core/providers.py",
        "src/whaxon/core/store.py",
    )
    missing = [asset for asset in required_assets if asset not in text or not _repo_path(asset).exists()]
    assert not missing, "G01 crosswalk has missing deployment/source assets: " + ", ".join(missing)
    assert "bounded inventory" in text.lower()
    assert "not production" in text.lower()

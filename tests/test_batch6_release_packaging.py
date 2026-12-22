"""Batch 6 packaging, release, and qualification contracts."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from scripts.qualify_offline_install import _install_requirement, _package_version

ROOT = Path(__file__).resolve().parents[1]


def test_package_identity_is_stable_and_not_beta():
    metadata = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = metadata["project"]
    version = project["version"]
    assert version == "1.0.0"
    assert project["classifiers"]
    assert "Development Status :: 5 - Production/Stable" in project["classifiers"]
    assert "Development Status :: 4 - Beta" not in project["classifiers"]
    assert project["urls"]["Repository"] == "https://github.com/andreipath26/WHAXON-AI-Forensics"
    assert project["urls"]["Homepage"] == project["urls"]["Repository"]
    init = (ROOT / "src/whaxon/__init__.py").read_text(encoding="utf-8")
    assert re.search(r'^__version__\s*=\s*["\']1\.0\.0["\']$', init, re.MULTILINE)


def test_artifact_version_parser_handles_wheel_and_sdist():
    assert _package_version(Path("whaxon-1.0.0-py3-none-any.whl")) == "1.0.0"
    assert _package_version(Path("whaxon-1.0.0.tar.gz")) == "1.0.0"


def test_offline_optional_lane_uses_exact_artifact_kind_and_extras(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        "scripts.qualify_offline_install._run",
        lambda command, *, env, output=None: calls.append(command),
    )
    _install_requirement(
        tmp_path / "python",
        artifact=tmp_path / "whaxon-1.0.0.tar.gz",
        artifact_kind="sdist",
        wheelhouse=tmp_path / "wheelhouse",
        extras=("tui", "web"),
        env={},
    )
    assert calls == [[
        str(tmp_path / "python"), "-m", "pip", "install", "--no-index",
        "--find-links", str((tmp_path / "wheelhouse").resolve()),
        "--no-binary=whaxon", "whaxon[tui,web]==1.0.0",
    ]]


def test_offline_workflow_has_core_and_optional_matrix_lanes():
    workflow = (ROOT / ".github/workflows/offline-install-qualification.yml").read_text(encoding="utf-8")
    assert "extras: [core, tui, web, tui-web]" in workflow
    assert "--no-index" in (ROOT / "scripts/qualify_offline_install.py").read_text(encoding="utf-8")
    assert "cp dist/* wheelhouse/" in workflow


def test_upgrade_rollback_workflow_prepares_previous_release_locally():
    workflow = (ROOT / ".github/workflows/upgrade-rollback-qualification.yml").read_text(encoding="utf-8")
    script = (ROOT / "scripts/qualify_upgrade_rollback.py").read_text(encoding="utf-8")
    assert 'pip download --only-binary=:all: --dest previous "whaxon==0.11.16"' in workflow
    assert "--previous-artifact" in workflow
    assert '"--no-index"' in script
    assert '"--upgrade", "pip"' not in script


def test_release_workflow_publishes_github_release_artifacts():
    workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "contents: write" in workflow
    assert "gh release create" in workflow
    assert "gh release upload" in workflow
    assert "--verify-tag" in workflow

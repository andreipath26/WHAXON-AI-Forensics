"""Tests for exact-candidate distribution evidence."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from scripts.verify_release_artifacts import verify_artifacts


def _record_row(name: str, payload: bytes) -> list[str]:
    digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=").decode()
    return [name, f"sha256={digest}", str(len(payload))]


def _build_artifacts(root: Path) -> None:
    wheel = root / "whaxon-1.2.3-py3-none-any.whl"
    files = {
        "whaxon/__init__.py": b"__version__ = '1.2.3'\n",
        "whaxon-1.2.3.dist-info/METADATA": b"Metadata-Version: 2.1\nName: whaxon\nVersion: 1.2.3\n",
        "whaxon-1.2.3.dist-info/WHEEL": b"Wheel-Version: 1.0\n",
    }
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    for name, payload in files.items():
        writer.writerow(_record_row(name, payload))
    record_name = "whaxon-1.2.3.dist-info/RECORD"
    writer.writerow([record_name, "", ""])
    files[record_name] = record.getvalue().encode()
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)

    sdist = root / "whaxon-1.2.3.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        entries = {
            "whaxon-1.2.3/pyproject.toml": b"[project]\nname='whaxon'\nversion='1.2.3'\n",
            "whaxon-1.2.3/src/whaxon/__init__.py": b"__version__ = '1.2.3'\n",
            "whaxon-1.2.3/PKG-INFO": b"Metadata-Version: 2.1\nName: whaxon\nVersion: 1.2.3\n",
        }
        for name, payload in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


def test_artifact_manifest_binds_candidate_and_hashes(tmp_path: Path):
    _build_artifacts(tmp_path)
    manifest_path = tmp_path / "candidate.json"
    manifest = verify_artifacts(tmp_path, "a" * 40, "whaxon", "1.2.3", manifest_path)
    assert manifest["candidate"] == {
        "commit_sha": "a" * 40,
        "package": "whaxon",
        "version": "1.2.3",
    }
    assert len(manifest["artifacts"]) == 2
    assert manifest_path.is_file()


def test_artifact_manifest_rejects_tampered_existing_evidence(tmp_path: Path):
    _build_artifacts(tmp_path)
    manifest_path = tmp_path / "candidate.json"
    verify_artifacts(tmp_path, "b" * 40, "whaxon", "1.2.3", manifest_path)
    manifest_path.write_text(
        manifest_path.read_text().replace('"commit_sha": "' + "b" * 40, '"commit_sha": "' + "c" * 40)
    )
    with pytest.raises(ValueError, match="does not match"):
        verify_artifacts(tmp_path, "b" * 40, "whaxon", "1.2.3", manifest_path)


def test_artifact_verifier_rejects_record_hash_tampering(tmp_path: Path):
    _build_artifacts(tmp_path)
    wheel = tmp_path / "whaxon-1.2.3-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "a") as archive:
        archive.writestr("whaxon/__init__.py", b"x" * len(b"__version__ = '1.2.3'\n"))
    with pytest.raises(ValueError, match="RECORD hash mismatch"):
        verify_artifacts(tmp_path, "d" * 40, "whaxon", "1.2.3", tmp_path / "candidate.json")


def test_artifact_manifest_requires_full_candidate_sha(tmp_path: Path):
    _build_artifacts(tmp_path)
    with pytest.raises(ValueError, match="full 40-digit"):
        verify_artifacts(tmp_path, "abc1234", "whaxon", "1.2.3", tmp_path / "candidate.json")

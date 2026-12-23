"""Tests for compressed assessment archival and integrity verification (A207, A208, A211)."""
from __future__ import annotations

import tarfile

import pytest

from whaxon.core.archive_bundle import (
    ArchiveIntegrityError,
    create_assessment_archive,
    restore_assessment_archive,
    verify_assessment_archive,
)


def test_create_verify_and_restore_assessment_archive(tmp_path) -> None:
    src = tmp_path / "assessment"
    (src / "evidence").mkdir(parents=True)
    (src / "report.json").write_text('{"ok":true}', encoding="utf-8")
    (src / "evidence" / "probe.txt").write_text("evidence-line", encoding="utf-8")

    bundle = tmp_path / "out" / "bundle.tar.gz"
    manifest = create_assessment_archive(src, bundle, assessment_id="assess-42")
    assert len(manifest["files"]) == 2  # type: ignore[arg-type]

    verified = verify_assessment_archive(bundle)
    assert verified.ok is True
    assert verified.assessment_id == "assess-42"
    assert verified.file_count == 2

    restored = tmp_path / "restored"
    res = restore_assessment_archive(bundle, restored)
    assert res.ok is True
    assert (restored / "report.json").read_text(encoding="utf-8") == '{"ok":true}'
    assert (restored / "evidence" / "probe.txt").read_text(encoding="utf-8") == "evidence-line"


def test_verify_rejects_tampered_archive(tmp_path) -> None:
    src = tmp_path / "assessment"
    src.mkdir()
    (src / "notes.txt").write_text("original", encoding="utf-8")
    bundle = tmp_path / "bundle.tar.gz"
    create_assessment_archive(src, bundle, assessment_id="assess-99")

    # Rebuild tar with tampered notes.txt but original manifest
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(bundle, "r:gz") as orig, tarfile.open(tampered, "w:gz") as out:
        for member in orig.getmembers():
            data = orig.extractfile(member).read()  # type: ignore[union-attr]
            if member.name == "notes.txt":
                data = b"tampered"
                member.size = len(data)
            import io

            out.addfile(member, io.BytesIO(data))

    with pytest.raises(ArchiveIntegrityError, match="checksum mismatch"):
        verify_assessment_archive(tampered)

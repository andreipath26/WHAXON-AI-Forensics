"""P1 evidence attachment, atomic-write, and reference-retention boundaries."""
from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

import pytest

from whaxon.core.atomic_evidence import find_missing_evidence_refs, write_evidence_atomic
from whaxon.core.evidence_attachments import (
    attachment_digest,
    store_evidence_attachment,
)


def test_attachment_import_rejects_symlink_source_without_creating_evidence(tmp_path: Path):
    source = tmp_path / "source.txt"
    source.write_bytes(b"not a trusted source")
    link = tmp_path / "source-link.txt"
    try:
        link.symlink_to(source)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are unavailable")

    with pytest.raises(OSError):
        store_evidence_attachment(tmp_path, "job-1", link)
    evidence_dir = tmp_path / "evidence" / "job-1"
    assert list(evidence_dir.iterdir()) == []


def test_attachment_copy_failure_removes_unregistered_partial_file(tmp_path: Path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"evidence")

    def fail_copy(_src, _dest):
        raise RuntimeError("copy failed")

    with pytest.raises(RuntimeError, match="copy failed"):
        store_evidence_attachment(tmp_path, "job-1", source, copyfileobj=fail_copy)
    assert list((tmp_path / "evidence" / "job-1").iterdir()) == []


def test_atomic_evidence_rejects_symlink_target_and_parent(tmp_path: Path):
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"keep")
    link = tmp_path / "evidence.bin"
    try:
        link.symlink_to(victim)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are unavailable")

    with pytest.raises(ValueError, match="must not be a symlink"):
        write_evidence_atomic(link, b"overwrite")
    assert victim.read_bytes() == b"keep"

    outside = tmp_path / "outside"
    outside.mkdir()
    parent_link = tmp_path / "linked-parent"
    parent_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="parent must not be a symlink"):
        write_evidence_atomic(parent_link / "evidence.bin", b"escape")
    assert list(outside.iterdir()) == []


def test_atomic_evidence_is_digest_bound_durable_and_private(tmp_path: Path):
    target = tmp_path / "evidence" / "record.bin"
    payload = b"immutable evidence\x00"
    digest = write_evidence_atomic(target, payload)

    assert digest == hashlib.sha256(payload).hexdigest()
    assert target.read_bytes() == payload
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_reference_checks_reject_missing_escape_and_symlinked_evidence(tmp_path: Path):
    root = tmp_path / "evidence"
    root.mkdir()
    (root / "good.bin").write_bytes(b"good")
    (root / "directory").mkdir()
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"outside")
    try:
        (root / "linked.bin").symlink_to(root / "good.bin")
        (root / "escape.bin").symlink_to(outside)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are unavailable")

    refs = [
        "good.bin",
        "missing.bin",
        "../outside.bin",
        "directory",
        "linked.bin",
        "escape.bin",
        "\x00bad",
    ]
    assert find_missing_evidence_refs(root, refs) == refs[1:]


def test_attachment_digest_is_descriptor_bound_and_reports_size(tmp_path: Path):
    source = tmp_path / "source.bin"
    payload = os.urandom(257)
    source.write_bytes(payload)

    digest, size = attachment_digest(source)

    assert digest == hashlib.sha256(payload).hexdigest()
    assert size == len(payload)
\n
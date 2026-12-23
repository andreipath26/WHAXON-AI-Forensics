"""Compressed assessment archival (A207, A208) with integrity checksums (A211)."""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

ARCHIVE_SCHEMA_VERSION = "whaxon.assessment-archive.v1"
MAX_ARCHIVE_MEMBER_BYTES = 128 * 1024 * 1024


class ArchiveIntegrityError(ValueError):
    """Raised when an assessment archive fails safety or checksum validation."""


@dataclass(frozen=True)
class ArchiveVerificationResult:
    ok: bool
    assessment_id: str
    file_count: int
    manifest_sha256: str


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_relpath(rel: str) -> str:
    if not rel or rel.startswith("/") or "\\" in rel:
        raise ArchiveIntegrityError(f"unsafe archive member path: {rel!r}")
    parts = Path(rel).parts
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise ArchiveIntegrityError(f"unsafe archive member path: {rel!r}")
    return "/".join(parts)


def create_assessment_archive(
    source_dir: str | Path,
    output_archive: str | Path,
    *,
    assessment_id: str,
) -> dict[str, object]:
    """Package regular files in source_dir into a checksum-verified .tar.gz archive."""
    src = Path(source_dir).resolve()
    if not src.is_dir():
        raise ArchiveIntegrityError(f"source directory does not exist: {src}")
    out = Path(output_archive)
    out.parent.mkdir(parents=True, exist_ok=True)

    entries: list[dict[str, object]] = []
    files_to_pack: list[tuple[str, bytes]] = []

    for root, dirs, files in os.walk(src, followlinks=False):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        for name in files:
            candidate = root_path / name
            st = os.lstat(candidate)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise ArchiveIntegrityError(f"refusing non-regular file in archive: {candidate}")
            if st.st_size > MAX_ARCHIVE_MEMBER_BYTES:
                raise ArchiveIntegrityError(f"archive member exceeds size limit: {candidate}")
            rel = _safe_relpath(candidate.relative_to(src).as_posix())
            if rel == "manifest.json":
                continue
            payload = candidate.read_bytes()
            entries.append({
                "path": rel,
                "size": len(payload),
                "sha256": _sha256_bytes(payload),
            })
            files_to_pack.append((rel, payload))

    manifest = {
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "assessment_id": assessment_id,
        "created_at": int(time.time()),
        "files": entries,
    }
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")

    tmp = out.with_suffix(out.suffix + ".tmp")
    with tarfile.open(tmp, "w:gz") as tf:
        m_info = tarfile.TarInfo(name="manifest.json")
        m_info.size = len(manifest_bytes)
        m_info.mode = 0o600
        tf.addfile(m_info, io.BytesIO(manifest_bytes))

        for rel, payload in files_to_pack:
            info = tarfile.TarInfo(name=rel)
            info.size = len(payload)
            info.mode = 0o600
            tf.addfile(info, io.BytesIO(payload))

    os.chmod(tmp, 0o600)
    os.replace(tmp, out)
    return manifest


def verify_assessment_archive(archive_path: str | Path) -> ArchiveVerificationResult:
    """Verify archive structure, manifest schema, and SHA-256 digests of all members."""
    path = Path(archive_path)
    if not path.is_file():
        raise ArchiveIntegrityError(f"archive not found: {path}")

    with tarfile.open(path, "r:gz") as tf:
        members = tf.getmembers()
        by_name: dict[str, tarfile.TarInfo] = {}
        for member in members:
            if not member.isreg() or member.issym() or member.islnk():
                raise ArchiveIntegrityError(f"unsafe non-regular tar member: {member.name!r}")
            safe_name = _safe_relpath(member.name)
            if safe_name in by_name:
                raise ArchiveIntegrityError(f"duplicate tar member: {safe_name!r}")
            by_name[safe_name] = member

        if "manifest.json" not in by_name:
            raise ArchiveIntegrityError("archive missing manifest.json")
        m_file = tf.extractfile(by_name["manifest.json"])
        if m_file is None:
            raise ArchiveIntegrityError("cannot read manifest.json")
        manifest_bytes = m_file.read()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
        if manifest.get("schema_version") != ARCHIVE_SCHEMA_VERSION:
            raise ArchiveIntegrityError("unsupported archive manifest schema_version")

        expected_files = manifest.get("files")
        if not isinstance(expected_files, list):
            raise ArchiveIntegrityError("manifest files must be a list")

        seen_paths: set[str] = set()
        for item in expected_files:
            rel = _safe_relpath(str(item.get("path", "")))
            if rel not in by_name:
                raise ArchiveIntegrityError(f"archive missing expected file: {rel}")
            member = by_name[rel]
            extracted = tf.extractfile(member)
            if extracted is None:
                raise ArchiveIntegrityError(f"cannot extract member: {rel}")
            data = extracted.read()
            if len(data) != item.get("size"):
                raise ArchiveIntegrityError(f"size mismatch for {rel}")
            if _sha256_bytes(data) != item.get("sha256"):
                raise ArchiveIntegrityError(f"checksum mismatch for {rel}")
            seen_paths.add(rel)

        extra = set(by_name.keys()) - seen_paths - {"manifest.json"}
        if extra:
            raise ArchiveIntegrityError(f"unexpected unlisted archive members: {sorted(extra)}")

    return ArchiveVerificationResult(
        ok=True,
        assessment_id=str(manifest.get("assessment_id", "")),
        file_count=len(seen_paths),
        manifest_sha256=_sha256_bytes(manifest_bytes),
    )


def restore_assessment_archive(
    archive_path: str | Path,
    target_dir: str | Path,
) -> ArchiveVerificationResult:
    """Verify and atomically extract an assessment archive into target_dir."""
    verification = verify_assessment_archive(archive_path)
    dest = Path(target_dir).resolve()
    dest.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, "r:gz") as tf:
        for member in tf.getmembers():
            rel = _safe_relpath(member.name)
            if rel == "manifest.json":
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                raise ArchiveIntegrityError(f"cannot extract member: {rel}")
            out_path = (dest / rel).resolve()
            if not out_path.is_relative_to(dest):
                raise ArchiveIntegrityError(f"path escape rejected: {rel}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(extracted.read())
            os.chmod(out_path, 0o600)

    return verification

"""Safe persistence for operator-supplied evidence attachments.

This module deliberately deals only with the filesystem.  Metadata recording
belongs to the caller (the job store), so a failed copy can never leave a
partially registered evidence row behind.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Callable
from pathlib import Path


def attachment_digest(path: Path) -> tuple[str, int]:
    """Return the SHA-256 and byte size of a regular evidence attachment."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(Path(path), flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("evidence attachment must be a regular file")
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def store_evidence_attachment(
    data_dir: Path,
    job_id: str,
    source: Path,
    *,
    copyfileobj: Callable[..., object] = shutil.copyfileobj,
) -> Path:
    """Copy *source* into the job's private evidence directory.

    The returned path is the newly-created on-disk attachment.  The caller is
    responsible for recording the corresponding metadata row and deleting the
    returned file if that metadata write fails.  The copy is made under a
    unique name and is never allowed to overwrite an existing attachment.

    Source files must be regular files and must remain unchanged while being
    copied.  Destination directories are checked for symlinks and containment
    so an operator-controlled job identifier cannot redirect evidence outside
    the configured workspace.
    """
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", job_id):
        raise ValueError("invalid job id for evidence storage")

    root = data_dir.resolve(strict=True)
    job_dir = root / "evidence" / job_id
    for directory in (job_dir.parent, job_dir):
        if directory.is_symlink():
            raise ValueError("symlinked evidence directory is not supported")
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.resolve(strict=True) != directory:
            raise ValueError("evidence directory is outside its expected location")

    # Non-blocking mode prevents a FIFO supplied as the source from blocking
    # before the regular-file check.  O_BINARY avoids newline conversion on
    # Windows, where it exists.
    # O_NOFOLLOW closes the final-component symlink race between the path
    # supplied by the operator and the regular-file check below.  The source
    # is otherwise opened by descriptor, so edits or renames cannot redirect
    # the copy after this point.
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    src_fd = os.open(source, flags)
    destination: Path | None = None
    try:
        with os.fdopen(src_fd, "rb") as src:
            initial = os.fstat(src.fileno())
            if not stat.S_ISREG(initial.st_mode):
                raise ValueError("evidence source must be a regular file")
            dest_fd, disk_name = tempfile.mkstemp(prefix="attachment-", dir=job_dir)
            destination = Path(disk_name)
            with os.fdopen(dest_fd, "wb") as dest:
                copyfileobj(src, dest)
                dest.flush()
                final = os.fstat(src.fileno())
                # Do not register a partial or internally inconsistent copy if
                # another process edits the source while it is being imported.
                if (
                    initial.st_size != final.st_size
                    or initial.st_mtime_ns != final.st_mtime_ns
                    or initial.st_ctime_ns != final.st_ctime_ns
                    or os.fstat(dest.fileno()).st_size != initial.st_size
                ):
                    raise ValueError("evidence source changed during import")
                os.fsync(dest.fileno())
        return destination
    except BaseException:
        if destination is not None:
            destination.unlink(missing_ok=True)
        raise


def validate_evidence_attachment(data_dir: Path, relative_path: str) -> Path | None:
    """Validate an attachment path and return it, without mutating storage."""
    if not isinstance(relative_path, str) or not relative_path or "\x00" in relative_path:
        raise ValueError("evidence path must be a non-empty relative string")
    root = data_dir.resolve(strict=True)
    candidate = root / relative_path
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("evidence path escapes the data directory") from exc
    current = candidate.parent
    while current != root:
        if current.is_symlink():
            raise ValueError("symlinked evidence path is not supported")
        current = current.parent
    if candidate.is_symlink():
        raise ValueError("symlinked evidence path is not supported")
    try:
        info = candidate.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("evidence attachment must be a regular file")
    return candidate


def remove_evidence_attachment(data_dir: Path, relative_path: str) -> bool:
    """Remove one stored attachment without following a symlink."""
    candidate = validate_evidence_attachment(data_dir, relative_path)
    if candidate is None:
        return True
    os.unlink(candidate)
    return True
\n
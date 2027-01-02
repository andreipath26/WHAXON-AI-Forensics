"""Host-controlled atomic evidence recording (A105) and reference existence checks (A106)."""
from __future__ import annotations

import hashlib
import os
import stat
import tempfile
from collections.abc import Sequence
from pathlib import Path


def write_evidence_atomic(dest_path: str | Path, data: bytes) -> str:
    """Write evidence bytes atomically via temp-file + fsync + os.replace; returns SHA-256."""
    if not isinstance(data, bytes):
        raise TypeError("evidence payload must be bytes")
    # Do not resolve the final path: resolving it first would follow an
    # operator-controlled symlink and could overwrite a file outside the
    # evidence workspace.  Absolute lexical normalization keeps the final
    # component visible for the explicit symlink checks below.
    target = Path(os.path.abspath(os.fspath(dest_path)))
    target.parent.mkdir(parents=True, exist_ok=True)
    current = target.parent
    while True:
        if current.is_symlink():
            raise ValueError("evidence destination parent must not be a symlink")
        if current == current.parent:
            break
        current = current.parent
    if target.is_symlink():
        raise ValueError("evidence destination must not be a symlink")
    fd, tmp_name = tempfile.mkstemp(prefix=".ev-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
        # A successful replace is visible through the directory only after
        # its metadata is flushed.  This makes the atomic write durable on
        # filesystems that otherwise reorder the rename after a crash.
        if hasattr(os, "O_DIRECTORY"):
            dir_fd = os.open(
                target.parent,
                os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0),
            )
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise
    return hashlib.sha256(data).hexdigest()


def find_missing_evidence_refs(
    evidence_dir: str | Path,
    referenced_names: Sequence[str],
) -> list[str]:
    """Return any referenced evidence filenames missing or non-regular on disk (A106)."""
    root = Path(evidence_dir).resolve()
    missing: list[str] = []
    for name in referenced_names:
        if not isinstance(name, str) or not name or "\x00" in name:
            missing.append(name)
            continue
        candidate = Path(os.path.normpath(os.fspath(root / name)))
        try:
            candidate.relative_to(root)
        except ValueError:
            missing.append(name)
            continue
        current = candidate.parent
        unsafe_parent = False
        while current != root:
            if current.is_symlink():
                unsafe_parent = True
                break
            current = current.parent
        if unsafe_parent or candidate.is_symlink():
            missing.append(name)
            continue
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            missing.append(name)
            continue
        if not stat.S_ISREG(info.st_mode):
            missing.append(name)
    return missing
\n
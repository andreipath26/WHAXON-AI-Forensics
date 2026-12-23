"""Host-controlled atomic evidence recording (A105) and reference existence checks (A106)."""
from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path


def write_evidence_atomic(dest_path: str | Path, data: bytes) -> str:
    """Write evidence bytes atomically via temp-file + fsync + os.replace; returns SHA-256."""
    target = Path(dest_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".ev-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, target)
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
        candidate = (root / name).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():
            missing.append(name)
    return missing

"""Configurable diagnostic retention policy (A063)."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DiagnosticRetentionPolicy:
    max_age_days: int = 14
    max_total_bytes: int = 50 * 1024 * 1024

    def prune(self, diag_dir: str | Path, *, now: float | None = None) -> list[str]:
        root = Path(diag_dir)
        if not root.is_dir():
            return []
        cutoff = float(now if now is not None else time.time()) - (self.max_age_days * 86400)
        removed: list[str] = []
        remaining: list[tuple[float, int, Path]] = []

        for item in sorted(root.iterdir()):
            if not item.is_file():
                continue
            st = os.stat(item)
            if st.st_mtime < cutoff:
                item.unlink()
                removed.append(item.name)
            else:
                remaining.append((st.st_mtime, st.st_size, item))

        total = sum(sz for _, sz, _ in remaining)
        remaining.sort(key=lambda t: t[0])  # oldest first
        for _mtime, sz, path in remaining:
            if total <= self.max_total_bytes:
                break
            path.unlink()
            removed.append(path.name)
            total -= sz
        return removed

"""Filesystem confinement policy (A078) with workspace path bounds and cleanup."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path


class FilesystemConfinementError(ValueError):
    """Raised when a path escapes the confined workspace."""


@dataclass(frozen=True)
class TaskFilesystemSandbox:
    workspace_dir: Path
    read_only_dirs: tuple[Path, ...] = ()

    def resolve_write_path(self, rel_path: str) -> Path:
        root = self.workspace_dir.resolve()
        candidate = (root / rel_path).resolve()
        if not candidate.is_relative_to(root):
            raise FilesystemConfinementError(f"write path escapes workspace: {rel_path!r}")
        if any(candidate.is_relative_to(ro.resolve()) for ro in self.read_only_dirs):
            raise FilesystemConfinementError(f"write path targets read-only dir: {rel_path!r}")
        return candidate

    def cleanup(self) -> None:
        if self.workspace_dir.exists() and self.workspace_dir.is_dir():
            shutil.rmtree(self.workspace_dir, ignore_errors=True)

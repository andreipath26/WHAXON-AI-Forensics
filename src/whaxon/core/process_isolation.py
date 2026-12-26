"""Agent process isolation spec (A079): bounded resource limits and sanitized environment."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProcessIsolationSpec:
    max_memory_bytes: int = 512 * 1024 * 1024
    max_cpu_seconds: int = 120
    max_open_files: int = 256
    allowed_env_keys: tuple[str, ...] = ("PATH", "LANG", "LC_ALL")

    def sanitized_env(self, source_env: dict[str, str]) -> dict[str, str]:
        out = {k: source_env[k] for k in self.allowed_env_keys if k in source_env}
        out.setdefault("PATH", "/usr/bin:/bin")
        out.setdefault("LANG", "C.UTF-8")
        return out

"""Assessment-scoped shared worker memory (A003) with strict tenant/assessment isolation."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


@dataclass(frozen=True)
class MemoryEntry:
    assessment_id: str
    worker_id: str
    key: str
    value: str
    expires_at: float | None


@dataclass
class SharedWorkerMemory:
    """Isolated per-assessment key-value memory for coordinating workers."""

    clock: Callable[[], float] = time.time
    _entries: dict[tuple[str, str], MemoryEntry] = field(default_factory=dict)

    def put(
        self,
        *,
        assessment_id: str,
        worker_id: str,
        key: str,
        value: str,
        ttl_seconds: float | None = None,
    ) -> MemoryEntry:
        if not assessment_id.strip() or not key.strip():
            raise ValueError("assessment_id and key are required")
        exp = (self.clock() + ttl_seconds) if ttl_seconds is not None else None
        entry = MemoryEntry(
            assessment_id=assessment_id.strip(),
            worker_id=worker_id.strip(),
            key=key.strip(),
            value=value,
            expires_at=exp,
        )
        self._entries[(entry.assessment_id, entry.key)] = entry
        return entry

    def get(self, *, assessment_id: str, key: str) -> MemoryEntry | None:
        entry = self._entries.get((assessment_id.strip(), key.strip()))
        if entry is None:
            return None
        if entry.expires_at is not None and self.clock() >= entry.expires_at:
            self._entries.pop((assessment_id.strip(), key.strip()), None)
            return None
        return entry

    def list_for_assessment(self, assessment_id: str) -> list[MemoryEntry]:
        now = self.clock()
        aid = assessment_id.strip()
        return [
            e
            for e in self._entries.values()
            if e.assessment_id == aid and (e.expires_at is None or now < e.expires_at)
        ]

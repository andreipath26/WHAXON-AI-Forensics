"""Shared worker context projection (A016) from SharedWorkerMemory and GoalLedger."""
from __future__ import annotations

from typing import Any

from .shared_memory import SharedWorkerMemory


def build_shared_worker_context(
    memory: SharedWorkerMemory,
    *,
    assessment_id: str,
    worker_id: str,
    max_entries: int = 20,
) -> dict[str, Any]:
    """Build a bounded, assessment-isolated context snapshot for a worker."""
    entries = memory.list_for_assessment(assessment_id)[: max(0, max_entries)]
    return {
        "assessment_id": assessment_id,
        "worker_id": worker_id,
        "shared_facts": [
            {"key": e.key, "value": e.value, "from_worker": e.worker_id}
            for e in entries
        ],
        "grants_authority": False,
    }

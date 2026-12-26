"""Context-aware task briefing builder (A025)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def build_task_briefing(
    *,
    task_id: str,
    objective: str,
    target: str,
    allowed_tools: Sequence[str],
    prior_observations: Sequence[str],
    max_observations: int = 5,
) -> dict[str, Any]:
    """Assemble a bounded, scope-scoped task briefing for a worker agent."""
    if not task_id.strip() or not target.strip():
        raise ValueError("task_id and target are required")
    return {
        "task_id": task_id.strip(),
        "objective": objective.strip(),
        "target": target.strip(),
        "allowed_tools": list(allowed_tools),
        "prior_observations": list(prior_observations[-max(0, max_observations) :]),
        "grants_authority": False,
    }

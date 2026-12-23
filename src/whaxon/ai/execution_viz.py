"""Agent execution visualization projection (A174)."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .agent_accounting import HierarchicalBudgetLedger


def build_execution_visualization(
    *,
    mission_id: str,
    phase: str,
    steps: Sequence[dict[str, Any]],
    budget_ledger: HierarchicalBudgetLedger,
) -> dict[str, Any]:
    """Project persisted mission steps and agent budgets into a UI timeline/DAG (A174)."""
    nodes = [
        {
            "id": str(s.get("step_id", f"step-{idx}")),
            "label": str(s.get("action", "unknown")),
            "status": str(s.get("status", "pending")),
            "agent_id": str(s.get("agent_id", "planner")),
        }
        for idx, s in enumerate(steps)
    ]
    edges = [
        {"source": nodes[i]["id"], "target": nodes[i + 1]["id"]}
        for i in range(len(nodes) - 1)
    ]
    return {
        "mission_id": mission_id,
        "phase": phase,
        "nodes": nodes,
        "edges": edges,
        "budgets": budget_ledger.snapshot(),
    }

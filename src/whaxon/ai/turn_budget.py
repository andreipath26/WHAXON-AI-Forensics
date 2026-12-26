"""Hierarchical inference-turn budgets (A051)."""
from __future__ import annotations

from dataclasses import dataclass, field


class TurnBudgetExceededError(RuntimeError):
    """Raised when an agent or mission exceeds its inference-turn budget."""


@dataclass
class HierarchicalTurnBudget:
    """Enforces mission-wide and per-agent inference turn limits."""

    mission_max_turns: int
    per_agent_max_turns: int | None = None
    _turns_by_agent: dict[str, int] = field(default_factory=dict)

    @property
    def total_turns(self) -> int:
        return sum(self._turns_by_agent.values())

    def consume_turn(self, agent_id: str) -> int:
        aid = agent_id.strip()
        if not aid:
            raise ValueError("agent_id is required")
        current = self._turns_by_agent.get(aid, 0)
        if self.per_agent_max_turns is not None and current + 1 > self.per_agent_max_turns:
            raise TurnBudgetExceededError(
                f"agent {aid!r} exceeded per-agent turn limit {self.per_agent_max_turns}"
            )
        if self.total_turns + 1 > self.mission_max_turns:
            raise TurnBudgetExceededError(
                f"mission exceeded turn limit {self.mission_max_turns}"
            )
        self._turns_by_agent[aid] = current + 1
        return self._turns_by_agent[aid]

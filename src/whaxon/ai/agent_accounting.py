"""Prompt cache prefix stabilization (A044) and hierarchical agent budget accounting (A053, A267, A268)."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


class BudgetExceededError(RuntimeError):
    """Raised when a mission, agent, or step exceeds its token or USD budget."""


@dataclass(frozen=True)
class StabilizedPrefix:
    prefix_text: str
    cache_key: str


def stabilize_prompt_prefix(
    system_prompt: str,
    static_catalog: Sequence[Mapping[str, Any]],
) -> StabilizedPrefix:
    """Produce a deterministic, sorted prompt prefix and SHA-256 cache key (A044)."""
    sorted_catalog = sorted(
        (dict(item) for item in static_catalog),
        key=lambda d: str(d.get("id", "")),
    )
    catalog_json = json.dumps(
        sorted_catalog, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
    prefix = f"{system_prompt.strip()}\n\nSTATIC_CATALOG={catalog_json}"
    cache_key = hashlib.sha256(prefix.encode("utf-8")).hexdigest()
    return StabilizedPrefix(prefix_text=prefix, cache_key=cache_key)


@dataclass
class AgentUsage:
    agent_id: str
    tokens_in: int = 0
    tokens_out: int = 0
    usd_cost: float = 0.0
    steps: int = 0

    @property
    def total_tokens(self) -> int:
        return self.tokens_in + self.tokens_out


@dataclass
class HierarchicalBudgetLedger:
    """Enforces mission-wide, per-agent, and per-step token/USD budgets (A053, A268)."""

    mission_max_tokens: int
    mission_max_usd: float
    per_agent_max_tokens: int | None = None
    per_step_max_tokens: int | None = None
    _agents: dict[str, AgentUsage] = field(default_factory=dict)

    @property
    def mission_total_tokens(self) -> int:
        return sum(a.total_tokens for a in self._agents.values())

    @property
    def mission_total_usd(self) -> float:
        return sum(a.usd_cost for a in self._agents.values())

    def record_step(
        self,
        agent_id: str,
        *,
        tokens_in: int,
        tokens_out: int,
        usd_cost: float = 0.0,
    ) -> AgentUsage:
        step_tokens = max(0, tokens_in) + max(0, tokens_out)
        if self.per_step_max_tokens is not None and step_tokens > self.per_step_max_tokens:
            raise BudgetExceededError(
                f"step token count {step_tokens} exceeds per-step cap {self.per_step_max_tokens}"
            )
        agent = self._agents.setdefault(agent_id, AgentUsage(agent_id=agent_id))
        if (
            self.per_agent_max_tokens is not None
            and agent.total_tokens + step_tokens > self.per_agent_max_tokens
        ):
            raise BudgetExceededError(
                f"agent {agent_id!r} exceeds per-agent token cap {self.per_agent_max_tokens}"
            )
        if self.mission_total_tokens + step_tokens > self.mission_max_tokens:
            raise BudgetExceededError(
                f"mission exceeds token cap {self.mission_max_tokens}"
            )
        if self.mission_total_usd + max(0.0, usd_cost) > self.mission_max_usd:
            raise BudgetExceededError(
                f"mission exceeds USD cap {self.mission_max_usd}"
            )
        agent.tokens_in += max(0, tokens_in)
        agent.tokens_out += max(0, tokens_out)
        agent.usd_cost += max(0.0, usd_cost)
        agent.steps += 1
        return agent

    def snapshot(self) -> dict[str, Any]:
        return {
            "mission_total_tokens": self.mission_total_tokens,
            "mission_total_usd": round(self.mission_total_usd, 6),
            "agents": {
                aid: {
                    "tokens_in": u.tokens_in,
                    "tokens_out": u.tokens_out,
                    "total_tokens": u.total_tokens,
                    "usd_cost": round(u.usd_cost, 6),
                    "steps": u.steps,
                }
                for aid, u in sorted(self._agents.items())
            },
        }

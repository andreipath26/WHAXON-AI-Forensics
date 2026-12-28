"""Integrated context governance for AI planning and inference.

This module is the single deterministic composition point for context budgets,
history compaction/retrieval, tool selection, inference-turn limits, and usage
accounting. It never executes tools or authorizes external effects.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .agent_accounting import HierarchicalBudgetLedger
from .context_budget import (
    ContextAttribution,
    attribute_context_tokens,
    compact_history_preserving_evidence,
)
from .context_window import HistoricalSnippet, retrieve_relevant_history
from .costs import estimate_tokens
from .tool_envelope import select_tools_for_phase
from .turn_budget import HierarchicalTurnBudget


@dataclass(frozen=True)
class GovernedContext:
    """A bounded context package ready for a planner/provider."""

    categories: dict[str, Any]
    history: list[dict[str, Any]]
    historical_snippets: list[HistoricalSnippet]
    selected_tools: list[dict[str, Any]]
    attribution: ContextAttribution

    @property
    def total_tokens(self) -> int:
        return self.attribution.total_input_tokens


class ContextGovernor:
    """Composes deterministic context controls without dispatch authority."""

    def __init__(
        self,
        *,
        max_context_tokens: int = 8192,
        reserved_response_tokens: int = 1024,
        history_token_budget: int | None = None,
        mission_max_turns: int = 100,
        per_agent_max_turns: int | None = None,
        mission_max_tokens: int = 200_000,
        mission_max_usd: float = 0.0,
        per_agent_max_tokens: int | None = None,
        per_step_max_tokens: int | None = None,
    ) -> None:
        if max_context_tokens <= 0:
            raise ValueError("max_context_tokens must be positive")
        if reserved_response_tokens > max_context_tokens:
            raise ValueError("reserved_response_tokens cannot exceed max_context_tokens")
        self.max_context_tokens = max_context_tokens
        self.reserved_response_tokens = reserved_response_tokens
        self.history_token_budget = history_token_budget or max(
            1, max_context_tokens - reserved_response_tokens
        )
        self.turn_budget = HierarchicalTurnBudget(
            mission_max_turns=mission_max_turns,
            per_agent_max_turns=per_agent_max_turns,
        )
        self.usage = HierarchicalBudgetLedger(
            mission_max_tokens=mission_max_tokens,
            mission_max_usd=mission_max_usd,
            per_agent_max_tokens=per_agent_max_tokens,
            per_step_max_tokens=per_step_max_tokens,
        )

    def build(
        self,
        *,
        categories: Mapping[str, Any],
        history: Sequence[Mapping[str, Any]] = (),
        historical_snippets: Sequence[HistoricalSnippet] = (),
        scope_id: str = "",
        query: str = "",
        phase: str = "",
        catalog: Sequence[Mapping[str, Any]] = (),
        max_tools: int = 15,
        keep_recent_history: int = 4,
    ) -> GovernedContext:
        compacted = compact_history_preserving_evidence(
            history,
            token_budget=self.history_token_budget,
            keep_recent=keep_recent_history,
        )
        selected_history = retrieve_relevant_history(
            historical_snippets,
            scope_id=scope_id,
            query=query,
            token_budget=self.history_token_budget,
        ) if historical_snippets and scope_id else []
        selected_tools = select_tools_for_phase(
            catalog, phase=phase, max_tools=max_tools
        ) if catalog else []
        merged = dict(categories)
        merged["history"] = compacted
        merged["historical_context"] = [s.text for s in selected_history]
        merged["selected_tools"] = selected_tools
        attribution = attribute_context_tokens(
            merged,
            max_context_tokens=self.max_context_tokens,
            reserved_response_tokens=self.reserved_response_tokens,
        )
        if not attribution.within_budget:
            raise ValueError(
                f"context exceeds input budget by {-attribution.remaining_input_tokens} tokens"
            )
        return GovernedContext(
            categories=merged,
            history=compacted,
            historical_snippets=selected_history,
            selected_tools=selected_tools,
            attribution=attribution,
        )

    def consume_turn(self, agent_id: str) -> int:
        return self.turn_budget.consume_turn(agent_id)

    def record_inference(
        self,
        agent_id: str,
        *,
        tokens_in: int,
        tokens_out: int,
        usd_cost: float = 0.0,
    ) -> dict[str, Any]:
        usage = self.usage.record_step(
            agent_id,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            usd_cost=usd_cost,
        )
        return {
            "agent_id": usage.agent_id,
            "tokens_in": usage.tokens_in,
            "tokens_out": usage.tokens_out,
            "total_tokens": usage.total_tokens,
            "usd_cost": round(usage.usd_cost, 6),
            "steps": usage.steps,
            "mission": self.usage.snapshot(),
        }

    def estimate_context_tokens(self, value: Any) -> int:
        return estimate_tokens(str(value))

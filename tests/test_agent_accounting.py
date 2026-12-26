"""Tests for prompt cache prefix stabilization and hierarchical agent budgets (A044, A053, A267, A268)."""
from __future__ import annotations

import pytest

from whaxon.ai.agent_accounting import (
    BudgetExceededError,
    HierarchicalBudgetLedger,
    stabilize_prompt_prefix,
)


def test_stabilize_prompt_prefix_is_order_independent() -> None:
    p1 = stabilize_prompt_prefix("sys", [{"id": "b", "name": "B"}, {"id": "a", "name": "A"}])
    p2 = stabilize_prompt_prefix("sys", [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}])
    assert p1.cache_key == p2.cache_key
    assert p1.prefix_text == p2.prefix_text


def test_hierarchical_budget_enforces_step_agent_and_mission_caps() -> None:
    ledger = HierarchicalBudgetLedger(
        mission_max_tokens=100,
        mission_max_usd=1.0,
        per_agent_max_tokens=60,
        per_step_max_tokens=40,
    )
    ledger.record_step("planner", tokens_in=20, tokens_out=10, usd_cost=0.1)
    with pytest.raises(BudgetExceededError, match="per-step cap"):
        ledger.record_step("planner", tokens_in=30, tokens_out=20)
    with pytest.raises(BudgetExceededError, match="per-agent token cap"):
        ledger.record_step("planner", tokens_in=25, tokens_out=10)
    ledger.record_step("triage", tokens_in=30, tokens_out=10, usd_cost=0.2)
    with pytest.raises(BudgetExceededError, match="mission exceeds token cap"):
        ledger.record_step("summarizer", tokens_in=25, tokens_out=15)

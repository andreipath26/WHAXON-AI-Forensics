"""Tests for Batch 10 items 7-10: dynamic catalog, turn budget, tool analytics, provider compat."""
from __future__ import annotations

import pytest

from whaxon.ai.dynamic_catalog import retrieve_dynamic_catalog
from whaxon.ai.provider_compat import verify_registered_backends_contract
from whaxon.ai.turn_budget import HierarchicalTurnBudget, TurnBudgetExceededError
from whaxon.core.tool_analytics import ToolUsageAnalytics


def test_dynamic_catalog_turn_budget_analytics_and_compat() -> None:
    cat = [
        {"id": "sqlmap", "name": "sqlmap", "category": "sqli", "description": "SQL injection scanner"},
        {"id": "nmap", "name": "nmap", "category": "recon", "description": "Port scanner"},
    ]
    res = retrieve_dynamic_catalog(cat, query="sql injection", token_budget=500)
    assert res[0]["id"] == "sqlmap"

    tb = HierarchicalTurnBudget(mission_max_turns=3, per_agent_max_turns=2)
    assert tb.consume_turn("planner") == 1
    assert tb.consume_turn("planner") == 2
    with pytest.raises(TurnBudgetExceededError, match="per-agent"):
        tb.consume_turn("planner")
    assert tb.consume_turn("triage") == 1
    with pytest.raises(TurnBudgetExceededError, match="mission"):
        tb.consume_turn("summarizer")

    ta = ToolUsageAnalytics()
    ta.record("nmap", ok=True, findings_count=3, duration_ms=120.0)
    ta.record("nmap", ok=False, findings_count=0, duration_ms=80.0)
    assert ta.summary()["nmap"]["success_rate"] == 0.5

    compat = verify_registered_backends_contract()
    assert compat["bedrock"]["compatible"] is True
    assert compat["anthropic"]["compatible"] is True

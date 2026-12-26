from __future__ import annotations

import pytest

from whaxon.ai.context_governor import ContextGovernor
from whaxon.ai.context_window import HistoricalSnippet


def test_context_governor_composes_bounded_context_and_tool_selection() -> None:
    governor = ContextGovernor(
        max_context_tokens=1000,
        reserved_response_tokens=200,
        history_token_budget=200,
        mission_max_turns=3,
        per_agent_max_turns=2,
        mission_max_tokens=1000,
        mission_max_usd=1.0,
    )
    result = governor.build(
        categories={"system": "rules", "goal": "find SQL injection"},
        history=[
            {"step": 1, "summary": "old " * 100, "evidence_id": "ev-1"},
            {"step": 2, "summary": "recent"},
        ],
        historical_snippets=[
            HistoricalSnippet("h1", "scope-a", "SQL injection login", ("sqli",)),
            HistoricalSnippet("h2", "scope-b", "unrelated", ()),
        ],
        scope_id="scope-a",
        query="SQL login",
        phase="vulnerability",
        catalog=[
            {"id": "sqlmap", "category": "sqli"},
            {"id": "nmap", "category": "recon"},
        ],
    )
    assert result.attribution.within_budget
    assert result.history[-1]["step"] == 2
    assert result.historical_snippets[0].snippet_id == "h1"
    assert result.selected_tools[0]["id"] == "sqlmap"
    assert result.attribution.by_category["selected_tools"] > 0


def test_context_governor_enforces_turn_and_usage_budgets() -> None:
    governor = ContextGovernor(
        mission_max_turns=1,
        mission_max_tokens=10,
        mission_max_usd=0.1,
    )
    assert governor.consume_turn("planner") == 1
    with pytest.raises(Exception, match="mission"):
        governor.consume_turn("planner")
    governor.record_inference("planner", tokens_in=4, tokens_out=3, usd_cost=0.05)
    with pytest.raises(Exception, match="mission"):
        governor.record_inference("planner", tokens_in=4, tokens_out=4, usd_cost=0.05)

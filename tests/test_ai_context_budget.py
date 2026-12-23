"""Tests for AI context budget attribution, compaction, and role routing."""
from __future__ import annotations

from whaxon.ai.context_budget import (
    RoleModelRegistry,
    RoleModelSpec,
    attribute_context_tokens,
    compact_history_preserving_evidence,
)


def test_context_attribution_respects_reserved_response_budget() -> None:
    attr = attribute_context_tokens(
        {
            "system": "s" * 400,
            "catalog": [{"id": "nmap"}],
            "history": "h" * 200,
        },
        max_context_tokens=1000,
        reserved_response_tokens=300,
    )
    assert attr.input_budget == 700
    assert attr.by_category["system"] == 100
    assert attr.by_category["history"] == 50
    assert attr.within_budget is True
    assert attr.remaining_input_tokens > 0


def test_compaction_preserves_evidence_refs_from_older_steps() -> None:
    history = [
        {
            "step": 1,
            "summary": "x" * 600,
            "evidence_id": "ev-001",
            "evidence_refs": ["art-10", "art-11"],
        },
        {"step": 2, "summary": "y" * 600, "finding_id": "f-002"},
        {"step": 3, "summary": "recent-1"},
        {"step": 4, "summary": "recent-2"},
    ]
    compacted = compact_history_preserving_evidence(
        history, token_budget=180, keep_recent=2
    )
    assert compacted[0]["_compacted_steps"] == 2
    assert set(compacted[0]["preserved_evidence_refs"]) == {
        "ev-001",
        "art-10",
        "art-11",
        "f-002",
    }
    assert compacted[-1]["step"] == 4


def test_role_model_registry_falls_back_to_default() -> None:
    default = RoleModelSpec(role="default", provider="ollama", model="qwen2.5:7b")
    reg = RoleModelRegistry(default_spec=default)
    reg.register(
        RoleModelSpec(role="triage", provider="anthropic", model="claude-3-5-haiku-20241022")
    )
    assert reg.resolve("TRIAGE").model == "claude-3-5-haiku-20241022"
    assert reg.resolve("unknown-role").model == "qwen2.5:7b"

"""Tests for Batch 9 items 11-15: shared memory, knowledge lifecycle, pool, classifier, context."""
from __future__ import annotations

import time

import pytest

from whaxon.ai.context_window import HistoricalSnippet, retrieve_relevant_history
from whaxon.ai.failure_classifier import classify_provider_failure
from whaxon.ai.provider_health import ProviderHealthMonitor
from whaxon.ai.provider_pool import NoHealthyProviderError, ProviderPool
from whaxon.ai.shared_memory import SharedWorkerMemory
from whaxon.core.knowledge_lifecycle import KnowledgeItemState


def test_shared_memory_ttl_and_isolation() -> None:
    now = [100.0]
    mem = SharedWorkerMemory(clock=lambda: now[0])
    mem.put(assessment_id="a1", worker_id="w1", key="cookie_flag", value="HttpOnly missing", ttl_seconds=10.0)
    assert mem.get(assessment_id="a1", key="cookie_flag") is not None
    assert mem.get(assessment_id="a2", key="cookie_flag") is None
    now[0] += 11.0
    assert mem.get(assessment_id="a1", key="cookie_flag") is None


def test_knowledge_lifecycle_provider_pool_classifier_and_context() -> None:
    now = time.time()
    item = KnowledgeItemState(item_id="CWE-79", source="seed", ingested_at=now - 100 * 86400, freshness_ttl_days=90)
    assert item.is_stale(now=now) is True
    item.refresh(now=now)
    assert item.is_stale(now=now) is False
    item.deprecate("superseded")
    assert item.deprecated is True

    mon = ProviderHealthMonitor(failure_threshold=1, cooldown_seconds=60.0)
    mon.record_failure("openai", category="overload")
    pool = ProviderPool(providers=("openai", "anthropic"), health_monitor=mon)
    assert pool.next_available() == "anthropic"
    mon.record_failure("anthropic", category="auth")
    with pytest.raises(NoHealthyProviderError):
        pool.next_available()

    assert classify_provider_failure(TimeoutError("timeout")) == "overload"
    assert classify_provider_failure(RuntimeError("401 unauthorized")) == "auth"

    snips = [
        HistoricalSnippet("s1", "scope-1", "SQL injection on login endpoint", ("sqli",)),
        HistoricalSnippet("s2", "scope-2", "SQL injection on other tenant", ("sqli",)),
    ]
    res = retrieve_relevant_history(snips, scope_id="scope-1", query="SQL login", token_budget=500)
    assert [s.snippet_id for s in res] == ["s1"]

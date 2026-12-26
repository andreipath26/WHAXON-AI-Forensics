"""Tests for provider health monitoring, quota enforcement, and telemetry (A056, A059, A062)."""
from __future__ import annotations

import pytest

from whaxon.ai.provider_health import (
    ProviderHealthMonitor,
    ProviderQuota,
    ProviderQuotaExceededError,
)


def test_provider_health_circuit_breaker_and_recovery() -> None:
    now = [100.0]
    mon = ProviderHealthMonitor(
        failure_threshold=2, cooldown_seconds=10.0, clock=lambda: now[0]
    )
    mon.record_failure("anthropic", category="http_503", latency_ms=120.0)
    assert mon.is_available("anthropic")[0] is True

    mon.record_failure("anthropic", category="http_503", latency_ms=140.0)
    ok, reason = mon.is_available("anthropic")
    assert ok is False
    assert "circuit open" in reason

    now[0] += 11.0
    assert mon.is_available("anthropic")[0] is True
    mon.record_success("anthropic", tokens_in=50, tokens_out=25, latency_ms=80.0)
    snap = mon.snapshot()["anthropic"]
    assert snap["healthy"] is True
    assert snap["consecutive_failures"] == 0


def test_provider_quota_enforcement() -> None:
    mon = ProviderHealthMonitor()
    mon.set_quota("openai", ProviderQuota(max_tokens=100, max_usd=0.05))
    mon.record_success("openai", tokens_in=60, tokens_out=50, usd_cost=0.01)

    with pytest.raises(ProviderQuotaExceededError, match="token quota exceeded"):
        mon.check_quota("openai")

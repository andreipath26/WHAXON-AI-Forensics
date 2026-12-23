"""Provider health monitoring (A056), quota enforcement (A059), and telemetry (A062)."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field


class ProviderQuotaExceededError(RuntimeError):
    """Raised when a provider's configured token or USD quota is exhausted."""


@dataclass
class ProviderQuota:
    max_tokens: int | None = None
    max_usd: float | None = None


@dataclass
class ProviderMetrics:
    provider: str
    requests_ok: int = 0
    requests_failed: int = 0
    consecutive_failures: int = 0
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_usd: float = 0.0
    total_latency_ms: float = 0.0
    last_error_category: str = ""
    circuit_open_until: float = 0.0

    @property
    def avg_latency_ms(self) -> float:
        total = self.requests_ok + self.requests_failed
        return round(self.total_latency_ms / total, 2) if total > 0 else 0.0


@dataclass
class ProviderHealthMonitor:
    """Tracks per-provider health, latency telemetry, circuit state, and quotas."""

    failure_threshold: int = 3
    cooldown_seconds: float = 30.0
    clock: Callable[[], float] = time.monotonic
    _quotas: dict[str, ProviderQuota] = field(default_factory=dict)
    _metrics: dict[str, ProviderMetrics] = field(default_factory=dict)

    def set_quota(self, provider: str, quota: ProviderQuota) -> None:
        self._quotas[provider.strip().lower()] = quota

    def _entry(self, provider: str) -> ProviderMetrics:
        key = provider.strip().lower()
        if key not in self._metrics:
            self._metrics[key] = ProviderMetrics(provider=key)
        return self._metrics[key]

    def is_available(self, provider: str) -> tuple[bool, str]:
        m = self._entry(provider)
        now = self.clock()
        if m.circuit_open_until > now:
            remaining = round(m.circuit_open_until - now, 1)
            return False, f"circuit open for {m.provider} ({remaining}s remaining)"
        quota = self._quotas.get(m.provider)
        if quota:
            total_tokens = m.total_tokens_in + m.total_tokens_out
            if quota.max_tokens is not None and total_tokens >= quota.max_tokens:
                return False, f"token quota exceeded for {m.provider}"
            if quota.max_usd is not None and m.total_usd >= quota.max_usd:
                return False, f"USD quota exceeded for {m.provider}"
        return True, ""

    def check_quota(self, provider: str) -> None:
        ok, reason = self.is_available(provider)
        if not ok:
            raise ProviderQuotaExceededError(reason)

    def record_success(
        self,
        provider: str,
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        usd_cost: float = 0.0,
        latency_ms: float = 0.0,
    ) -> None:
        m = self._entry(provider)
        m.requests_ok += 1
        m.consecutive_failures = 0
        m.circuit_open_until = 0.0
        m.total_tokens_in += max(0, tokens_in)
        m.total_tokens_out += max(0, tokens_out)
        m.total_usd += max(0.0, usd_cost)
        m.total_latency_ms += max(0.0, latency_ms)

    def record_failure(
        self,
        provider: str,
        *,
        category: str,
        latency_ms: float = 0.0,
    ) -> None:
        m = self._entry(provider)
        m.requests_failed += 1
        m.consecutive_failures += 1
        m.last_error_category = category
        m.total_latency_ms += max(0.0, latency_ms)
        if m.consecutive_failures >= self.failure_threshold:
            m.circuit_open_until = self.clock() + self.cooldown_seconds

    def snapshot(self) -> dict[str, dict[str, object]]:
        out: dict[str, dict[str, object]] = {}
        for key, m in sorted(self._metrics.items()):
            ok, reason = self.is_available(key)
            out[key] = {
                "healthy": ok,
                "status_reason": reason,
                "requests_ok": m.requests_ok,
                "requests_failed": m.requests_failed,
                "consecutive_failures": m.consecutive_failures,
                "total_tokens": m.total_tokens_in + m.total_tokens_out,
                "total_usd": round(m.total_usd, 6),
                "avg_latency_ms": m.avg_latency_ms,
                "last_error_category": m.last_error_category,
            }
        return out

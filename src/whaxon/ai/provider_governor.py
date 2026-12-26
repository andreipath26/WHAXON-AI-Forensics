"""Integrated provider governance for selection, health, quota, failure and config controls."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .failure_classifier import classify_provider_failure
from .provider_config import ProviderConfig, ProviderConfigStore
from .provider_health import ProviderHealthMonitor
from .provider_pool import NoHealthyProviderError, ProviderPool


@dataclass(frozen=True)
class ProviderDecision:
    provider: str
    config: dict[str, Any]
    reason: str = ""


class ProviderGovernor:
    """Single deterministic provider admission point.

    This class selects only configured, healthy, in-quota providers. It does
    not execute network requests and never exposes provider secrets.
    """

    def __init__(
        self,
        *,
        configs: ProviderConfigStore | None = None,
        health: ProviderHealthMonitor | None = None,
        providers: tuple[str, ...] = (),
    ) -> None:
        self.configs = configs or ProviderConfigStore()
        self.health = health or ProviderHealthMonitor()
        self.pool = ProviderPool(providers=tuple(providers), health_monitor=self.health)

    def register(self, config: ProviderConfig, *, quota: Any = None) -> None:
        self.configs.set(config)
        if quota is not None:
            self.health.set_quota(config.provider, quota)
        if config.provider.strip().lower() not in self.pool.providers:
            self.pool.providers = (*self.pool.providers, config.provider.strip().lower())

    def select(self) -> ProviderDecision:
        provider = self.pool.next_available()
        config = self.configs.get(provider)
        if config is None:
            raise NoHealthyProviderError(f"provider {provider!r} has no configuration")
        return ProviderDecision(provider=provider, config=config.to_safe_dict())

    def record_success(
        self,
        provider: str,
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        usd_cost: float = 0.0,
        latency_ms: float = 0.0,
    ) -> None:
        self.health.record_success(
            provider,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            usd_cost=usd_cost,
            latency_ms=latency_ms,
        )

    def record_failure(
        self,
        provider: str,
        error: Exception,
        *,
        latency_ms: float = 0.0,
    ) -> str:
        category = classify_provider_failure(error)
        self.health.record_failure(provider, category=category, latency_ms=latency_ms)
        return category

    def safe_configurations(self) -> dict[str, dict[str, Any]]:
        return self.configs.export_safe()

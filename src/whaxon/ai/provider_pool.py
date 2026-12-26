"""Provider pooling (A055) integrated with ProviderHealthMonitor circuit state."""
from __future__ import annotations

from dataclasses import dataclass, field

from .provider_health import ProviderHealthMonitor


class NoHealthyProviderError(RuntimeError):
    """Raised when all providers in the pool are unhealthy or over quota."""


@dataclass
class ProviderPool:
    """Deterministic priority/round-robin pool over registered provider names."""

    providers: tuple[str, ...]
    health_monitor: ProviderHealthMonitor = field(default_factory=ProviderHealthMonitor)
    _cursor: int = 0

    def next_available(self) -> str:
        if not self.providers:
            raise NoHealthyProviderError("provider pool is empty")
        n = len(self.providers)
        for offset in range(n):
            idx = (self._cursor + offset) % n
            candidate = self.providers[idx]
            ok, _reason = self.health_monitor.is_available(candidate)
            if ok:
                self._cursor = (idx + 1) % n
                return candidate
        raise NoHealthyProviderError("no healthy provider available in pool")

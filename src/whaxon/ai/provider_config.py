"""Provider configuration management (A067) with secret redaction on export."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ProviderConfig:
    provider: str
    model: str
    host: str = ""
    api_key: str = ""
    timeout_seconds: float = 60.0
    max_tokens: int = 1024
    temperature: float = 0.1

    def to_safe_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "host": self.host,
            "api_key_configured": bool(self.api_key),
            "timeout_seconds": self.timeout_seconds,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
        }


@dataclass
class ProviderConfigStore:
    """In-memory validated store for provider configurations."""

    _configs: dict[str, ProviderConfig] = field(default_factory=dict)

    def set(self, cfg: ProviderConfig) -> None:
        if cfg.timeout_seconds <= 0 or cfg.max_tokens < 1:
            raise ValueError("timeout_seconds and max_tokens must be positive")
        self._configs[cfg.provider.strip().lower()] = cfg

    def get(self, provider: str) -> ProviderConfig | None:
        return self._configs.get(provider.strip().lower())

    def export_safe(self) -> dict[str, dict[str, Any]]:
        return {k: v.to_safe_dict() for k, v in sorted(self._configs.items())}

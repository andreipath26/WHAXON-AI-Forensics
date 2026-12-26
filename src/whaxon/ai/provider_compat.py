"""Provider compatibility verification (A061) across registered LLM backends."""
from __future__ import annotations

from .providers.backends import BACKENDS
from .providers.backends.base import LLMBackend


def verify_registered_backends_contract() -> dict[str, dict[str, object]]:
    """Verify every registered backend class implements LLMBackend contract safely."""
    report: dict[str, dict[str, object]] = {}
    for name, cls in sorted(BACKENDS.items()):
        is_sub = issubclass(cls, LLMBackend)
        has_chat = callable(getattr(cls, "chat", None))
        has_avail = callable(getattr(cls, "available", None))
        report[name] = {
            "compatible": is_sub and has_chat and has_avail,
            "is_llm_backend": is_sub,
            "has_chat": has_chat,
            "has_available": has_avail,
        }
    return report

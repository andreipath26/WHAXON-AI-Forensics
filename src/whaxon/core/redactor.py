"""Unified credential & sensitive-data redactor (A108) across exports and traffic."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(authorization|cookie|set-cookie|password|passwd|secret|api[_-]?key|token|private[_-]?key)"
)
_TEXT_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----"),
)


def redact_text(value: str) -> str:
    out = value
    for pat in _TEXT_SECRET_PATTERNS:
        out = pat.sub(r"\1[REDACTED]", out) if pat.groups else pat.sub("[REDACTED]", out)
    return out


def redact_mapping(obj: Any) -> Any:
    """Recursively redact sensitive keys and token patterns in dicts/lists."""
    if isinstance(obj, Mapping):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            ks = str(k)
            if _SENSITIVE_KEY_RE.search(ks):
                cleaned[ks] = "[REDACTED]"
            else:
                cleaned[ks] = redact_mapping(v)
        return cleaned
    if isinstance(obj, list):
        return [redact_mapping(item) for item in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj

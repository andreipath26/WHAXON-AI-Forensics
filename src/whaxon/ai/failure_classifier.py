"""Unified provider failure classification taxonomy (A057)."""
from __future__ import annotations

import re

_AUTH_RE = re.compile(r"(?i)\b(401|403|unauthorized|forbidden|invalid[_ ]api[_ ]key|auth)\b")
_QUOTA_RE = re.compile(r"(?i)\b(quota|insufficient_quota|billing|budget)\b")
_OVERLOAD_RE = re.compile(r"(?i)\b(429|502|503|504|529|rate[_ -]?limit|overloaded|timeout)\b")
_NETWORK_RE = re.compile(r"(?i)\b(unreachable|connection|dns|socket|tls|ssl)\b")
_POLICY_RE = re.compile(r"(?i)\b(scope|policy|denied|approval|broker)\b")


def classify_provider_failure(exc: Exception) -> str:
    """Classify a provider exception into a canonical failure category."""
    status = getattr(exc, "status_code", None)
    if status in {401, 403}:
        return "auth"
    if status in {429, 502, 503, 504, 529}:
        return "overload"
    msg = str(exc)
    if _POLICY_RE.search(msg):
        return "policy_denied"
    if _AUTH_RE.search(msg):
        return "auth"
    if _QUOTA_RE.search(msg):
        return "quota"
    if _OVERLOAD_RE.search(msg) or isinstance(exc, TimeoutError):
        return "overload"
    if _NETWORK_RE.search(msg):
        return "network"
    return "unknown"

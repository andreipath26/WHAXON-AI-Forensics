"""Context budget attribution (A041), compaction (A043), and role routing (A060)."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .costs import estimate_tokens


@dataclass(frozen=True)
class ContextAttribution:
    """Per-category token attribution with reserved response headroom (A041, A052)."""

    max_context_tokens: int
    reserved_response_tokens: int
    by_category: dict[str, int]

    @property
    def input_budget(self) -> int:
        return max(0, self.max_context_tokens - self.reserved_response_tokens)

    @property
    def total_input_tokens(self) -> int:
        return sum(self.by_category.values())

    @property
    def within_budget(self) -> bool:
        return self.total_input_tokens <= self.input_budget

    @property
    def remaining_input_tokens(self) -> int:
        return self.input_budget - self.total_input_tokens


def attribute_context_tokens(
    categories: Mapping[str, Any],
    *,
    max_context_tokens: int = 8192,
    reserved_response_tokens: int = 1024,
) -> ContextAttribution:
    """Compute deterministic token attribution across context categories."""
    if max_context_tokens < 0 or reserved_response_tokens < 0:
        raise ValueError("token budgets must be non-negative")
    counts: dict[str, int] = {}
    for name, value in categories.items():
        if value is None:
            counts[str(name)] = 0
        elif isinstance(value, str):
            counts[str(name)] = estimate_tokens(value)
        else:
            counts[str(name)] = estimate_tokens(json.dumps(value, default=str))
    return ContextAttribution(
        max_context_tokens=max_context_tokens,
        reserved_response_tokens=reserved_response_tokens,
        by_category=counts,
    )


def compact_history_preserving_evidence(
    history: Sequence[Mapping[str, Any]],
    *,
    token_budget: int,
    keep_recent: int = 4,
) -> list[dict[str, Any]]:
    """Compact older history items while preserving evidence/finding references (A043)."""
    items = [dict(h) for h in history]
    if not items:
        return []

    def _tokens(seq: list[dict[str, Any]]) -> int:
        return estimate_tokens(json.dumps(seq, default=str))

    if _tokens(items) <= token_budget:
        return items

    tail = items[-max(1, keep_recent) :] if keep_recent > 0 else []
    head = items[: max(0, len(items) - len(tail))]

    preserved_evidence: list[str] = []
    for entry in head:
        for key in ("evidence_id", "evidence_ref", "finding_id", "attempt_id"):
            val = entry.get(key)
            if val and str(val) not in preserved_evidence:
                preserved_evidence.append(str(val))
        refs = entry.get("evidence_refs")
        if isinstance(refs, (list, tuple)):
            for ref in refs:
                if ref and str(ref) not in preserved_evidence:
                    preserved_evidence.append(str(ref))

    sentinel: dict[str, Any] = {
        "_compacted_steps": len(head),
        "preserved_evidence_refs": preserved_evidence,
    }
    compacted = ([sentinel] if head else []) + tail
    while len(compacted) > 1 and _tokens(compacted) > token_budget:
        # Drop oldest non-sentinel turn while keeping the evidence sentinel intact.
        drop_idx = 1 if head else 0
        compacted.pop(drop_idx)
    return compacted


@dataclass(frozen=True)
class RoleModelSpec:
    role: str
    provider: str
    model: str
    max_context_tokens: int = 8192
    reserved_response_tokens: int = 1024


@dataclass
class RoleModelRegistry:
    """Deterministic role-specific model selection with fallback (A060)."""

    default_spec: RoleModelSpec
    overrides: dict[str, RoleModelSpec] = field(default_factory=dict)

    def register(self, spec: RoleModelSpec) -> None:
        self.overrides[spec.role.strip().lower()] = spec

    def resolve(self, role: str) -> RoleModelSpec:
        return self.overrides.get(role.strip().lower(), self.default_spec)

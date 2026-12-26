"""Dynamic tool catalog retrieval (A049) within strict token budgets."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from .costs import estimate_tokens


def retrieve_dynamic_catalog(
    catalog: Sequence[Mapping[str, Any]],
    *,
    query: str,
    token_budget: int = 800,
    max_tools: int = 10,
) -> list[dict[str, Any]]:
    """Return top matching catalog entries fitting within token_budget."""
    terms = {t for t in query.lower().split() if len(t) > 1}
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for item in catalog:
        tid = str(item.get("id", ""))
        hay = f"{tid} {item.get('name', '')} {item.get('category', '')} {item.get('description', '')}".lower()
        hits = sum(1 for t in terms if t in hay)
        if hits > 0 or not terms:
            scored.append((-hits, tid, dict(item)))
    scored.sort(key=lambda x: (x[0], x[1]))

    selected: list[dict[str, Any]] = []
    used = 0
    for _neg, _tid, entry in scored[:max_tools]:
        cost = estimate_tokens(json.dumps(entry, default=str))
        if used + cost > token_budget:
            continue
        selected.append(entry)
        used += cost
    return selected

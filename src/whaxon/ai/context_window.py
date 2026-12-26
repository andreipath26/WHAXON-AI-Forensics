"""Context window enforcement (A040, A042) and historical context retrieval (A045)."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .costs import estimate_tokens


@dataclass(frozen=True)
class HistoricalSnippet:
    snippet_id: str
    scope_id: str
    text: str
    tags: tuple[str, ...] = ()


def retrieve_relevant_history(
    snippets: Sequence[HistoricalSnippet],
    *,
    scope_id: str,
    query: str,
    token_budget: int = 1000,
    max_items: int = 5,
) -> list[HistoricalSnippet]:
    """Retrieve scope-matched historical snippets ranked by keyword overlap within token_budget."""
    q_terms = {t for t in query.lower().split() if len(t) > 2}
    scored: list[tuple[int, str, HistoricalSnippet]] = []
    for snip in snippets:
        if snip.scope_id != scope_id:
            continue
        hay = f"{snip.text} {' '.join(snip.tags)}".lower()
        overlap = sum(1 for term in q_terms if term in hay)
        if overlap > 0 or not q_terms:
            scored.append((-overlap, snip.snippet_id, snip))
    scored.sort(key=lambda item: (item[0], item[1]))

    selected: list[HistoricalSnippet] = []
    used = 0
    for _neg, _sid, snip in scored[:max_items]:
        cost = estimate_tokens(snip.text)
        if used + cost > token_budget:
            continue
        selected.append(snip)
        used += cost
    return selected

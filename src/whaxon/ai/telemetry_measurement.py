"""AI inference cost (A279) and context consumption measurement (A280)."""
from __future__ import annotations


def measure_ai_efficiency(
    *,
    total_tokens_in: int,
    total_tokens_out: int,
    total_usd: float,
    steps: int,
    max_context_tokens: int,
) -> dict[str, float | int]:
    """Compute per-step cost, token efficiency, and context utilization."""
    total_tokens = max(0, total_tokens_in) + max(0, total_tokens_out)
    utilization = (
        round((total_tokens_in / max(1, steps)) / max(1, max_context_tokens), 4)
        if steps > 0
        else 0.0
    )
    return {
        "total_tokens": total_tokens,
        "total_usd": round(max(0.0, total_usd), 6),
        "avg_tokens_per_step": round(total_tokens / steps, 2) if steps > 0 else 0.0,
        "avg_context_utilization": min(1.0, utilization),
    }

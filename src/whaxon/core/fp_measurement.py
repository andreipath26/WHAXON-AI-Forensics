"""False-positive measurement (A277) across tools and review outcomes."""
from __future__ import annotations

from collections import defaultdict


def measure_false_positive_rates(
    outcomes: list[tuple[str, bool]],
) -> dict[str, object]:
    """Compute overall and per-tool FP rates from (tool_id, is_false_positive) pairs."""
    total = len(outcomes)
    fp_total = sum(1 for _tool, is_fp in outcomes if is_fp)
    by_tool: dict[str, list[bool]] = defaultdict(list)
    for tool, is_fp in outcomes:
        by_tool[tool].append(is_fp)

    per_tool = {
        tool: {
            "total": len(vals),
            "false_positives": sum(1 for v in vals if v),
            "false_positive_rate": round(sum(1 for v in vals if v) / len(vals), 4),
        }
        for tool, vals in sorted(by_tool.items())
    }
    return {
        "total_reviewed": total,
        "false_positives": fp_total,
        "overall_fp_rate": round(fp_total / total, 4) if total > 0 else 0.0,
        "per_tool": per_tool,
    }

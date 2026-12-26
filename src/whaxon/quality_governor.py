"""Unified quality and measurement facade for coverage, cost and context metrics."""
from __future__ import annotations

from typing import Any

from whaxon.ai.telemetry_measurement import measure_ai_efficiency
from whaxon.core.coverage_ledger import CoverageLedger
from whaxon.core.coverage_measurement import measure_assessment_coverage


class QualityGovernor:
    """Produces deterministic, evidence-friendly quality metrics."""

    def coverage(self, ledger: CoverageLedger) -> dict[str, object]:
        return measure_assessment_coverage(ledger)

    def ai_efficiency(
        self,
        *,
        total_tokens_in: int,
        total_tokens_out: int,
        total_usd: float,
        steps: int,
        max_context_tokens: int,
    ) -> dict[str, float | int]:
        return measure_ai_efficiency(
            total_tokens_in=total_tokens_in,
            total_tokens_out=total_tokens_out,
            total_usd=total_usd,
            steps=steps,
            max_context_tokens=max_context_tokens,
        )

    def snapshot(self, *, coverage: CoverageLedger, ai: dict[str, Any]) -> dict[str, Any]:
        return {"coverage": self.coverage(coverage), "ai": dict(ai)}

"""Tool usage analytics (A054): invocation counts, success rates, and finding yield."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ToolStat:
    tool_id: str
    invocations: int = 0
    successes: int = 0
    failures: int = 0
    findings_produced: int = 0
    total_duration_ms: float = 0.0

    @property
    def success_rate(self) -> float:
        return round(self.successes / self.invocations, 4) if self.invocations > 0 else 0.0


@dataclass
class ToolUsageAnalytics:
    """Aggregates per-tool runtime reliability and finding yield."""

    _stats: dict[str, ToolStat] = field(default_factory=dict)

    def record(
        self,
        tool_id: str,
        *,
        ok: bool,
        findings_count: int = 0,
        duration_ms: float = 0.0,
    ) -> ToolStat:
        tid = tool_id.strip().lower()
        st = self._stats.setdefault(tid, ToolStat(tool_id=tid))
        st.invocations += 1
        if ok:
            st.successes += 1
        else:
            st.failures += 1
        st.findings_produced += max(0, int(findings_count))
        st.total_duration_ms += max(0.0, float(duration_ms))
        return st

    def summary(self) -> dict[str, dict[str, object]]:
        return {
            tid: {
                "invocations": s.invocations,
                "success_rate": s.success_rate,
                "findings_produced": s.findings_produced,
            }
            for tid, s in sorted(self._stats.items())
        }

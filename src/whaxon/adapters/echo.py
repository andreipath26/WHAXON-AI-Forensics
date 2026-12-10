"""Local echo fixture adapter for V2 pipeline qualification."""
from __future__ import annotations

from ..core.findings import Finding
from .base import Adapter
from .registry import register


class EchoAdapter(Adapter):
    """Turn fixture output into a durable, explicitly non-security observation."""

    tool_id = "echo"

    def parse(self, lines, ctx=None):
        ctx = ctx or {}
        output = [text for _stream, text in lines]
        if not output:
            return []
        return [Finding(
            kind="execution_fixture",
            severity="info",
            source="echo",
            data={
                "target": str(ctx.get("target", "")),
                "output": output[:100],
                "observation": "local_fixture_only",
                "security_finding": False,
            },
            raw_line="\n".join(output)[:4000],
            remediation="",
            impact="Local execution-pipeline fixture; no target network activity is performed.",
            references=(),
        )]


register(EchoAdapter())

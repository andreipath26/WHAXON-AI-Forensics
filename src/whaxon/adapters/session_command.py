"""Adapters for plan-approved SSH and WMI command evidence."""
from __future__ import annotations

from ..core.findings import Finding
from .base import Adapter
from .registry import register


class SessionCommandAdapter(Adapter):
    """Preserve command/output provenance as an observation, never a vuln finding."""

    def __init__(self, tool_id: str, transport: str) -> None:
        self.tool_id = tool_id
        self.transport = transport

    def parse(self, lines, ctx=None):
        ctx = ctx or {}
        output = [text for _stream, text in lines]
        if not output:
            return []
        raw = "\n".join(output)
        return [Finding(
            kind="remote_command_observation",
            severity="info",
            source=self.tool_id,
            data={
                "transport": self.transport,
                "target": str(ctx.get("target", "")),
                "session_id": str(ctx.get("session_id", "")),
                "command": str(ctx.get("command", ""))[:8192],
                "output": raw[:12000],
                "observation": "approved_remote_command_output",
                "security_finding": False,
            },
            raw_line=raw[:4000],
            remediation="",
            impact="Records output from a plan-approved remote command; it does not independently verify a security finding.",
            references=(),
        )]


register(SessionCommandAdapter("ssh_cmd", "ssh"))
register(SessionCommandAdapter("wmi_exec", "wmi"))

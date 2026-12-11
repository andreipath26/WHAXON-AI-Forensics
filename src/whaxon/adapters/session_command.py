"""Adapters for plan-approved SSH and WMI command evidence."""
from __future__ import annotations

from typing import ClassVar

from ..core.findings import Finding
from .base import Adapter
from .registry import register


class SessionCommandAdapter(Adapter):
    """Preserve command/output provenance as an observation, never a vuln finding."""

    transport: str

    def __init__(self, transport: str) -> None:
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


class SSHCommandAdapter(SessionCommandAdapter):
    tool_id: ClassVar[str] = "ssh_cmd"

    def __init__(self) -> None:
        super().__init__("ssh")


class WMIExecAdapter(SessionCommandAdapter):
    tool_id: ClassVar[str] = "wmi_exec"

    def __init__(self) -> None:
        super().__init__("wmi")


register(SSHCommandAdapter())
register(WMIExecAdapter())

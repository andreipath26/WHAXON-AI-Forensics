"""Hydra adapter with credential values redacted before evidence persistence."""
from __future__ import annotations

import re

from ..core.findings import Finding
from .base import Adapter
from .registry import register

_SUCCESS_RE = re.compile(
    r"^\\[(?P<port>\\d+)\\]\\[(?P<module>[^\\]]+)\\]\\s+host:\\s*(?P<host>\\S+)"
    r"(?:\\s+misc:\\s*.*?)?\\s+login:\\s*(?P<login>\\S+)\\s+password:\\s*(?P<password>\\S+)"
)


def redact_success_line(line: str) -> str:
    """Replace Hydra's plaintext success secret before JobOutput is persisted."""
    value = (line or "").strip()
    match = _SUCCESS_RE.match(value)
    if not match:
        return value
    return (
        f"[{match.group('port')}][{match.group('module')}] host: "
        f"{match.group('host')} login: {match.group('login')} password: [REDACTED]"
    )


class HydraAdapter(Adapter):
    tool_id = "hydra"

    def parse(self, lines, ctx=None):
        out = []
        seen = set()
        for _stream, text in (lines or []):
            safe_line = redact_success_line(str(text or ""))
            match = _SUCCESS_RE.match(safe_line)
            if not match:
                continue
            port = int(match.group("port"))
            service = match.group("module")
            host = match.group("host")
            username = match.group("login")
            key = (host, port, service, username)
            if key in seen:
                continue
            seen.add(key)
            out.append(Finding(
                kind="credential_check_success",
                severity="high",
                source="hydra",
                data={
                    "host": host,
                    "port": port,
                    "service": service,
                    "username": username,
                    "authenticated": True,
                    "secret_value": "redacted",
                },
                raw_line=safe_line[:200],
                remediation="Rotate the tested account credential and review authentication logs.",
                impact="Hydra reported successful authentication; plaintext credential values are redacted.",
                references=("https://github.com/vanhauser-thc/thc-hydra",),
            ))
        return out


register(HydraAdapter())

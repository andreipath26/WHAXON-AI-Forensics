"""Metasploit finding parser and retired adapter execution gate.

Metasploit module execution belongs exclusively to the typed Engine V2 RPC
provider. This adapter remains registered only for parsing/compatibility; it
cannot become a second execution authority.
"""
from __future__ import annotations

import re
import shlex

from .base import Adapter
from .registry import register

_MODULE_RE = re.compile(r"^msf:(?P<type>exploit|auxiliary|post):(?P<path>.+)$")


def _record_pivot(store, parent_job_id, session_id, via_exploit):
    """Persist exploit-to-session provenance without performing execution."""
    if store is None:
        return "pivot evidence store is unavailable"
    conn = None
    try:
        from ..core import pivot

        conn = store._conn()
        pivot.add_edge(
            conn,
            parent_kind="exploit",
            parent_id=str(parent_job_id or "?"),
            child_kind="session",
            child_id=str(session_id),
            relation="from_exploit",
            evidence=str(via_exploit or ""),
        )
        return ""
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def parse_msf_tool_id(tool_id: str) -> tuple[str, str] | None:
    """Return ``(module_type, module_path)`` or ``None`` for non-MSF IDs."""
    match = _MODULE_RE.match(tool_id)
    if not match:
        return None
    return match.group("type"), match.group("path")


def parse_kv_args(extra_args: str) -> dict:
    """Parse ``KEY=value`` tokens for V2 proposal compatibility."""
    out: dict = {}
    if not extra_args:
        return out
    try:
        tokens = shlex.split(extra_args)
    except ValueError:
        tokens = extra_args.split()
    for token in tokens:
        if "=" not in token:
            continue
        key, _, value = token.partition("=")
        out[key.strip()] = value.strip()
    return out


class MsfAdapter(Adapter):
    tool_id = "msf"

    def __init__(self, client=None) -> None:
        # Retained only so old construction sites remain import-compatible.
        del client

    def parse(self, lines, ctx=None):
        """MSF findings are normalized by the typed V2 provider."""
        del lines, ctx
        return []

    def run_module(self, tool_id: str, extra_args: str, ctx: dict | None = None):
        """Reject the removed direct module-execution authority."""
        del tool_id, extra_args, ctx
        raise RuntimeError(
            "Metasploit module execution requires a task-specific, approved "
            "Engine V2 workflow"
        )


register(MsfAdapter())

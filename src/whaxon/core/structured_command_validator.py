"""Structured command-policy validation (A070) before argv construction."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .command_policy import CommandPolicyError, validate_argv_command


def validate_structured_tool_proposal(
    *,
    tool_id: str,
    target: str,
    flags: tuple[str, ...],
    allowed_flags: frozenset[str],
    catalog: Mapping[str, Mapping[str, Any]],
) -> list[str]:
    """Validate a structured tool proposal against catalog and flag allowlists."""
    if tool_id not in catalog:
        raise CommandPolicyError(f"unknown catalog tool: {tool_id!r}")
    for flag in flags:
        if flag not in allowed_flags:
            raise CommandPolicyError(f"flag {flag!r} not in allowlist for {tool_id!r}")
    argv = [tool_id, *flags, target]
    validate_argv_command(argv)
    return argv
